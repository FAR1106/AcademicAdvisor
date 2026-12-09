"""Registration, email verification, sign-in, demo access, sessions and password reset.

The role of a signed-in user always comes from the database. The `portal` a user signs in
through is only checked against it (to point people at the right form); it never grants a role.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.auth import service
from backend.app.auth.dependencies import forbid_demo, get_current_user
from backend.app.auth.security import hash_password, keyed_hash, password_problem, verify_password
from backend.app.core import audit, mailer, rate_limit
from backend.app.database.connection import get_db
from backend.app.database.models import (ROLE_COLLEGE_ADMIN, ROLE_STUDENT, ROLE_SUPER_ADMIN, CollegeRegistrationRequest,
                                         Institution, RefreshToken, Role, StudentProfile, User, UserSession, utcnow)
from backend.app.institutions.service import InstitutionType, check_new_college, clean_domains, clean_website, email_domain
from shared.config import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])

# Compared against when the email is unknown, so response time does not reveal which emails exist.
_DUMMY_HASH = hash_password("not-a-real-password-0")
Portal = Literal["student", "college_admin", "super_admin"]
PORTAL_ROLE = {"student": ROLE_STUDENT, "college_admin": ROLE_COLLEGE_ADMIN, "super_admin": ROLE_SUPER_ADMIN}
PORTAL_NAME = {ROLE_STUDENT: "Student", ROLE_COLLEGE_ADMIN: "College Admin", ROLE_SUPER_ADMIN: "Platform Super Admin"}


# ------------------------------------------------------------------ schemas


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    portal: Portal | None = None


class StudentRegistration(BaseModel):
    institution_id: int
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    student_number: str | None = Field(default=None, max_length=60)


class CollegeAdminRegistration(BaseModel):
    admin_full_name: str = Field(min_length=2, max_length=200)
    designation: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    password: str = Field(min_length=1, max_length=200)
    institution_name: str = Field(min_length=3, max_length=200)
    institution_type: InstitutionType
    allowed_email_domains: list[str]
    website: str = Field(min_length=4, max_length=300)
    country: str = Field(min_length=2, max_length=120)
    address: str = Field(min_length=5, max_length=300)
    city: str | None = Field(default=None, max_length=120)
    verification_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v: list[str]) -> list[str]:
        return clean_domains(v)

    @field_validator("website")
    @classmethod
    def _website(cls, v: str) -> str:
        return clean_website(v)


class VerifyBody(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    purpose: Literal["student", "college_admin"]


class ResendBody(BaseModel):
    email: EmailStr
    purpose: Literal["student", "college_admin"]


class DemoBody(BaseModel):
    role: Portal


class ForgotBody(BaseModel):
    email: EmailStr


class ResetBody(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class ProfileBody(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    current_password: str | None = None
    new_password: str | None = Field(default=None, min_length=1, max_length=200)


PURPOSE = {"student": "student_signup", "college_admin": "college_admin_request"}


# ------------------------------------------------------------------ helpers


def user_view(user: User) -> dict:
    inst = user.institution
    view = {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role_name, "is_demo": user.is_demo,
            "email_verified": user.email_verified_at is not None,
            "institution": {"id": inst.id, "name": inst.name, "slug": inst.slug, "status": inst.status, "is_demo": inst.is_demo} if inst else None,
            "created_at": user.created_at.isoformat() + "Z"}
    if user.student_profile:
        view["student_number"] = user.student_profile.student_number
    if user.admin_profile:
        view["designation"] = user.admin_profile.designation
    return view


def _session_response(db: Session, user: User, request: Request, response: Response, demo: bool = False) -> dict:
    token = service.start_session(db, user, request, response, demo=demo)
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_in": get_settings().access_token_expire_minutes * 60,
            "user": user_view(user)}


def _check_password(password: str, email: str, name: str) -> None:
    problem = password_problem(password, email, name)
    if problem:
        raise HTTPException(422, problem)


def _delivery_note(mode: str) -> dict:
    note = {"delivery": mode}
    if mode == "outbox":
        note["delivery_note"] = (f"Email is not configured on this server (development mode). The message was written to "
                                 f"{mailer.outbox_path_hint()} on the server instead of being sent.")
    return note


# --------------------------------------------------------------- registration


@router.post("/register/student", status_code=201)
def register_student(body: StudentRegistration, request: Request, db: Session = Depends(get_db)) -> dict:
    """Creates an unverified student account and emails a verification code. Always creates a student."""
    rate_limit.check("register_ip", rate_limit.client_ip(request))
    inst = db.get(Institution, body.institution_id)
    if inst is None or inst.status != "approved":
        raise HTTPException(404, "College not found")
    email = body.email.lower()
    if email_domain(email) not in inst.allowed_email_domains:
        raise HTTPException(422, f"Use your {inst.name} email address. Accepted domains: "
                                 + ", ".join("@" + d for d in inst.allowed_email_domains) + ".")
    student_number = (body.student_number or "").strip() or None
    if inst.require_student_id and not student_number:
        raise HTTPException(422, f"{inst.name} requires your student ID or registration number.")
    _check_password(body.password, email, body.full_name)

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        if existing.email_verified_at is None and existing.role_name == ROLE_STUDENT and existing.institution_id == inst.id:
            # Unfinished sign-up: update it and send a fresh code instead of failing.
            existing.full_name, existing.password_hash = body.full_name.strip(), hash_password(body.password)
            user = existing
        else:
            raise HTTPException(409, "An account with this email already exists. Sign in or reset your password.")
    else:
        role = db.scalar(select(Role).where(Role.name == ROLE_STUDENT))
        user = User(institution_id=inst.id, role_id=role.id, email=email, full_name=body.full_name.strip(),
                    password_hash=hash_password(body.password), is_demo=False)
        db.add(user)
        db.flush()
    if student_number:
        clash = db.scalar(select(StudentProfile.id).where(StudentProfile.institution_id == inst.id,
                                                          StudentProfile.student_number == student_number, StudentProfile.user_id != user.id))
        if clash:
            raise HTTPException(409, "This student ID is already registered. Sign in or contact your college administrator.")
    if user.student_profile is None:
        db.add(StudentProfile(user_id=user.id, institution_id=inst.id, student_number=student_number))
    else:
        user.student_profile.student_number = student_number
    try:
        mode = service.send_verification_code(db, email, "student_signup", user_id=user.id, name=user.full_name)
    except mailer.EmailDeliveryError as exc:
        db.rollback()
        raise HTTPException(503, str(exc))
    audit.record(db, "student.registration_started", institution_id=inst.id, user_id=user.id, entity_type="user", entity_id=user.id)
    db.commit()
    return {"status": "verification_required", "email": email, **_delivery_note(mode)}


@router.post("/register/college-admin", status_code=201)
def register_college_admin(body: CollegeAdminRegistration, request: Request, db: Session = Depends(get_db)) -> dict:
    """Records a college + administrator application. Nothing is granted until a super admin approves it."""
    rate_limit.check("register_ip", rate_limit.client_ip(request))
    email = body.email.lower()
    if email_domain(email) not in body.allowed_email_domains:
        raise HTTPException(422, "Use an official email address at one of the college's email domains.")
    _check_password(body.password, email, body.admin_full_name)
    check_new_college(db, body.institution_name, body.allowed_email_domains, email)
    open_request = db.scalar(select(CollegeRegistrationRequest).where(
        CollegeRegistrationRequest.status.in_(("email_unverified", "pending")),
        (func.lower(CollegeRegistrationRequest.institution_name) == body.institution_name.strip().lower())
        | (CollegeRegistrationRequest.admin_email == email)))
    if open_request is not None:
        if open_request.status == "email_unverified" and open_request.admin_email == email:
            db.delete(open_request)  # restarting an unfinished application
            db.flush()
        else:
            raise HTTPException(409, "An application for this college or email is already waiting for review.")
    req = CollegeRegistrationRequest(
        status="email_unverified", institution_name=body.institution_name.strip(), institution_type=body.institution_type,
        website=body.website, address=body.address.strip(), city=body.city, country=body.country.strip(),
        allowed_email_domains=body.allowed_email_domains, admin_full_name=body.admin_full_name.strip(),
        admin_email=email, designation=body.designation.strip(), phone=body.phone, verification_notes=body.verification_notes,
        password_hash=hash_password(body.password))
    db.add(req)
    db.flush()
    try:
        mode = service.send_verification_code(db, email, "college_admin_request", request_id=req.id, name=req.admin_full_name)
    except mailer.EmailDeliveryError as exc:
        db.rollback()
        raise HTTPException(503, str(exc))
    db.commit()
    return {"status": "verification_required", "email": email, "request_id": req.id, **_delivery_note(mode)}


@router.post("/verify-email")
def verify_email(body: VerifyBody, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email = body.email.lower()
    rate_limit.check("verify_account", email)
    row = service.check_verification_code(db, email, PURPOSE[body.purpose], body.code)
    if body.purpose == "student":
        user = db.get(User, row.user_id) if row.user_id else None
        if user is None:
            raise HTTPException(400, "The code is incorrect or has expired. Request a new code if needed.")
        user.email_verified_at = user.email_verified_at or utcnow()
        audit.record(db, "student.registered", institution_id=user.institution_id, user_id=user.id, entity_type="user", entity_id=user.id)
        return {"status": "verified", **_session_response(db, user, request, response)}
    req = db.get(CollegeRegistrationRequest, row.request_id) if row.request_id else None
    if req is None or req.status != "email_unverified":
        raise HTTPException(400, "The code is incorrect or has expired. Request a new code if needed.")
    req.status, req.email_verified_at = "pending", utcnow()
    audit.record(db, "college.registration_requested", entity_type="college_registration_request", entity_id=req.id,
                 details={"institution_name": req.institution_name})
    db.commit()
    s = get_settings()
    notified = service.notify_super_admins(
        db, f"New college application: {req.institution_name}",
        f"{req.institution_name} ({req.institution_type or 'institution'}, {req.country or 'country not given'}) has applied to join "
        f"AcademicAdvisor.\n\nContact: {req.admin_full_name}, {req.designation} <{req.admin_email}> (email verified)\n"
        f"Student email domains: {', '.join(req.allowed_email_domains)}\n\n"
        f"Review it under College Management: {s.app_base_url.rstrip('/')}/platform/colleges?tab=pending\n")
    audit.record(db, "college.registration_notified", entity_type="college_registration_request", entity_id=req.id,
                 details={"super_admins_notified": notified})
    db.commit()
    return {"status": "pending_review", "request_id": req.id,
            "message": "Your email is verified and the application is now Pending Approval. The platform administrator has been "
                       "notified; you can sign in once it is approved."}


@router.post("/resend-verification")
def resend_verification(body: ResendBody, db: Session = Depends(get_db)) -> dict:
    """Always returns the same response, whether or not a pending sign-up exists for the email."""
    email = body.email.lower()
    rate_limit.check("resend_account", email)
    mode = mailer.delivery_mode()
    if body.purpose == "student":
        user = db.scalar(select(User).where(User.email == email, User.email_verified_at.is_(None)))
        if user is not None:
            mode = service.send_verification_code(db, email, "student_signup", user_id=user.id, name=user.full_name)
    else:
        req = db.scalar(select(CollegeRegistrationRequest).where(CollegeRegistrationRequest.admin_email == email,
                                                                 CollegeRegistrationRequest.status == "email_unverified"))
        if req is not None:
            mode = service.send_verification_code(db, email, "college_admin_request", request_id=req.id, name=req.admin_full_name)
    db.commit()
    return {"status": "sent_if_pending", **_delivery_note(mode)}


# ------------------------------------------------------------------- sign in


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    email = body.email.lower()
    rate_limit.check("login_ip", rate_limit.client_ip(request))
    rate_limit.check("login_account", email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        pending = db.scalar(select(CollegeRegistrationRequest.status).where(CollegeRegistrationRequest.admin_email == email,
                                                                            CollegeRegistrationRequest.status == "pending"))
        if pending and body.portal == "college_admin":
            raise HTTPException(403, {"code": "registration_pending",
                                      "message": "Your college registration is still waiting for approval by the platform administrator."})
        raise HTTPException(401, "Incorrect email or password")
    if not verify_password(body.password, user.password_hash):
        audit.record(db, "auth.login_failed", institution_id=user.institution_id, user_id=user.id)
        db.commit()
        raise HTTPException(401, "Incorrect email or password")
    if body.portal and PORTAL_ROLE[body.portal] != user.role_name:
        raise HTTPException(403, {"code": "wrong_portal", "role": user.role_name,
                                  "message": f"This is a {PORTAL_NAME[user.role_name]} account. Use the {PORTAL_NAME[user.role_name]} sign-in."})
    if user.email_verified_at is None:
        raise HTTPException(403, {"code": "email_not_verified", "message": "Verify your email address to finish creating your account."})
    if not user.is_active:
        raise HTTPException(403, "This account is not active. Contact your college administrator.")
    if user.role_name != ROLE_SUPER_ADMIN:
        status = user.institution.status if user.institution else "missing"
        if status != "approved":
            raise HTTPException(403, "Your college is not active on the platform.")
    audit.record(db, "auth.login", institution_id=user.institution_id, user_id=user.id)
    return _session_response(db, user, request, response)


@router.get("/demo-status")
def demo_status(db: Session = Depends(get_db)) -> dict:
    """Which quick-demo roles are available. Exposes no credentials."""
    s = get_settings()
    if not s.demo_access_enabled:
        return {"enabled": False, "roles": {}, "message": "Quick demo access is disabled on this server (DEMO_ACCESS_ENABLED=false)."}
    roles = {}
    for portal, role in PORTAL_ROLE.items():
        roles[portal] = db.scalar(select(User.id).join(Role).where(User.is_demo.is_(True), User.is_active.is_(True), Role.name == role)) is not None
    missing = [p for p, ok in roles.items() if not ok]
    college = db.scalar(select(Institution.name).where(Institution.is_demo.is_(True)).order_by(Institution.id))
    return {"enabled": True, "roles": roles, "college": college,
            "message": None if not missing else "Some demo accounts are not set up. Run: python scripts/manage.py setup-demo"}


@router.post("/demo-login")
def demo_login(body: DemoBody, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Signs in to a pre-configured demo account. Uses the normal session machinery; no credentials leave the server."""
    rate_limit.check("demo_ip", rate_limit.client_ip(request))
    if not get_settings().demo_access_enabled:
        raise HTTPException(404, "Quick demo access is disabled on this server.")
    role = PORTAL_ROLE[body.role]
    user = db.scalar(select(User).join(Role).where(User.is_demo.is_(True), User.is_active.is_(True), Role.name == role).order_by(User.id))
    if user is None:
        raise HTTPException(503, "The demo account for this role is not set up. An administrator must run: python scripts/manage.py setup-demo")
    if role != ROLE_SUPER_ADMIN and (user.institution is None or not user.institution.is_demo or user.institution.status != "approved"):
        raise HTTPException(503, "The demo college is not available. An administrator must run: python scripts/manage.py setup-demo")
    audit.record(db, "auth.demo_login", institution_id=user.institution_id, user_id=user.id, details={"role": role})
    return _session_response(db, user, request, response, demo=True)


@router.post("/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db),
            aa_refresh: str | None = Cookie(default=None)) -> dict:
    rate_limit.check("refresh_ip", rate_limit.client_ip(request))
    if not aa_refresh:
        raise HTTPException(401, "Not signed in")
    try:
        user, token = service.rotate(db, aa_refresh, response)
    except HTTPException:
        service.clear_cookie(response)
        raise
    if user.role_name != ROLE_SUPER_ADMIN and (user.institution is None or user.institution.status != "approved"):
        db.rollback()
        raise HTTPException(403, "Your college is not active on the platform.")
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_in": get_settings().access_token_expire_minutes * 60,
            "user": user_view(user)}


@router.post("/logout")
def logout(response: Response, db: Session = Depends(get_db), aa_refresh: str | None = Cookie(default=None)) -> dict:
    """Revokes the session behind the refresh cookie (works even when the access token has expired)."""
    if aa_refresh:
        row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == keyed_hash(aa_refresh)))
        if row is not None:
            service.revoke_session(db, row.session_id, "logout")
            db.commit()
    service.clear_cookie(response)
    return {"status": "signed_out"}


# ------------------------------------------------------------ password reset


@router.post("/forgot-password")
def forgot_password(body: ForgotBody, request: Request, db: Session = Depends(get_db)) -> dict:
    """Same response whether or not the account exists."""
    rate_limit.check("forgot_ip", rate_limit.client_ip(request))
    email = body.email.lower()
    user = db.scalar(select(User).where(User.email == email))
    mode = mailer.delivery_mode()
    if user is not None and user.is_active and not user.is_demo:
        try:
            mode = service.send_password_reset(db, user)
            audit.record(db, "auth.password_reset_requested", institution_id=user.institution_id, user_id=user.id)
            db.commit()
        except mailer.EmailDeliveryError as exc:
            db.rollback()
            raise HTTPException(503, str(exc))
    return {"status": "sent_if_exists",
            "message": "If an account exists for this email, a reset link has been sent.", **_delivery_note(mode)}


@router.post("/reset-password")
def reset_password(body: ResetBody, request: Request, db: Session = Depends(get_db)) -> dict:
    rate_limit.check("reset_ip", rate_limit.client_ip(request))
    user, invitation = service.consume_password_reset(db, body.token)
    _check_password(body.password, user.email, user.full_name)
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or utcnow()  # the link proves control of the mailbox
    service.revoke_all_sessions(db, user.id, "password_reset")
    audit.record(db, "college_admin.invitation_accepted" if invitation else "auth.password_reset",
                 institution_id=user.institution_id, user_id=user.id)
    db.commit()
    if invitation:
        return {"status": "invitation_accepted", "portal": user.role_name,
                "message": "Your administrator account is active. Sign in with your new password."}
    return {"status": "password_reset", "portal": user.role_name,
            "message": "Your password has been changed. Sign in with the new password."}


# ------------------------------------------------------------------- profile


@router.get("/me")
def me(user: User = Depends(get_current_user)) -> dict:
    return user_view(user)


@router.patch("/me")
def update_me(body: ProfileBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    session_id = getattr(user, "session_id", None)
    user = db.get(User, user.id)
    if body.full_name:
        user.full_name = body.full_name.strip()
    if body.new_password:
        forbid_demo(user, "Demo account passwords cannot be changed.")
        if not body.current_password or not verify_password(body.current_password, user.password_hash):
            raise HTTPException(403, "Current password is incorrect")
        _check_password(body.new_password, user.email, user.full_name)
        user.password_hash = hash_password(body.new_password)
        # sign out every other session; keep this one
        for other in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None),
                                                          UserSession.id != session_id)):
            other.revoked_at, other.revoked_reason = utcnow(), "password_changed"
        audit.record(db, "user.password_changed", institution_id=user.institution_id, user_id=user.id)
    db.commit()
    return user_view(user)
