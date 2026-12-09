"""Public college list and platform super-admin endpoints.

A demo super admin (Quick Demo Access) sees and changes only demo colleges; registration
applications and accounts of real colleges are hidden from it.
"""
from __future__ import annotations

import psutil
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, or_, select, true
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import ensure_may_modify, forbid_demo, require_super_admin
from backend.app.auth.service import revoke_all_sessions, send_admin_invitation
from backend.app.catalog.service import invalidate_cache
from backend.app.core import audit, mailer
from backend.app.database.connection import check_database, get_db
from backend.app.database.models import (ROLE_COLLEGE_ADMIN, ROLE_STUDENT, AdapterVersion, AuditLog,
                                         ChatMessage, ChatSession, CollegeRegistrationRequest, Course, DatasetUpload,
                                         DatasetVersion, Institution, Role, User, utcnow)
from backend.app.institutions.service import (InstitutionType, add_college_admin, clean_domains, clean_website, create_college,
                                              domains_taken, name_taken)
from models.common import model_installed, ollama_status_from_thread
from shared import embedding_service
from shared.config import get_settings

router = APIRouter(tags=["institutions"])


class InstitutionCreate(BaseModel):
    """A college added directly by the platform. Its first administrator receives an invitation to set a password."""
    institution_name: str = Field(min_length=3, max_length=200)
    institution_type: InstitutionType = "University"
    website: str | None = Field(default=None, max_length=300)
    country: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    allowed_email_domains: list[str]
    require_student_id: bool = False
    admin_full_name: str = Field(min_length=2, max_length=200)
    admin_email: EmailStr
    designation: str | None = Field(default=None, max_length=120)

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v: list[str]) -> list[str]:
        return clean_domains(v)

    @field_validator("website")
    @classmethod
    def _website(cls, v):
        return clean_website(v) if v else None


class InstitutionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    institution_type: InstitutionType | None = None
    website: str | None = Field(default=None, max_length=300)
    country: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    allowed_email_domains: list[str] | None = None
    require_student_id: bool | None = None

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v):
        return clean_domains(v) if v is not None else v

    @field_validator("website")
    @classmethod
    def _website(cls, v):
        return clean_website(v) if v else v


class AdminInvite(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    designation: str | None = Field(default=None, max_length=120)


class DecisionBody(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ActiveBody(BaseModel):
    is_active: bool


def institution_view(inst: Institution, extra: dict | None = None) -> dict:
    view = {"id": inst.id, "name": inst.name, "slug": inst.slug, "status": inst.status, "is_demo": inst.is_demo,
            "website": inst.website, "institution_type": inst.institution_type, "country": inst.country, "address": inst.address,
            "allowed_email_domains": inst.allowed_email_domains,
            "require_student_id": inst.require_student_id, "published_version_id": inst.published_version_id,
            "created_at": inst.created_at.isoformat() + "Z", "approved_at": inst.approved_at.isoformat() + "Z" if inst.approved_at else None}
    if extra:
        view.update(extra)
    return view


def scoped(query, actor: User, column=Institution.is_demo):
    """Restrict a query to demo colleges for demo super admins."""
    return query.where(column.is_(True)) if actor.is_demo else query


# ------------------------------------------------------------------- public


@router.get("/institutions/public")
def public_institutions(db: Session = Depends(get_db)) -> list[dict]:
    """Active colleges for the student sign-up form."""
    rows = db.scalars(select(Institution).where(Institution.status == "approved").order_by(Institution.name)).all()
    return [{"id": i.id, "name": i.name, "allowed_email_domains": i.allowed_email_domains, "require_student_id": i.require_student_id,
             "is_demo": i.is_demo} for i in rows]


# --------------------------------------------------------------- colleges


def _get(db: Session, actor: User, institution_id: int) -> Institution:
    inst = db.get(Institution, institution_id)
    if inst is None or (actor.is_demo and not inst.is_demo):
        raise HTTPException(404, "Institution not found")
    return inst


@router.get("/platform/institutions")
def list_institutions(actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> list[dict]:
    insts = db.scalars(scoped(select(Institution), actor).order_by(Institution.created_at.desc())).all()
    students = dict(db.execute(select(User.institution_id, func.count()).join(Role).where(Role.name == ROLE_STUDENT).group_by(User.institution_id)).all())
    admins: dict[int, list[dict]] = {}
    for u in db.scalars(select(User).join(Role).where(Role.name == ROLE_COLLEGE_ADMIN).order_by(User.id)):
        admins.setdefault(u.institution_id, []).append(admin_view(u))
    last = dict(db.execute(select(AuditLog.institution_id, func.max(AuditLog.created_at)).group_by(AuditLog.institution_id)).all())
    versions = {v.id: v for v in db.scalars(select(DatasetVersion).where(DatasetVersion.id.in_([i.published_version_id for i in insts if i.published_version_id])))}
    out = []
    for i in insts:
        v = versions.get(i.published_version_id)
        out.append(institution_view(i, {"student_count": students.get(i.id, 0), "admins": admins.get(i.id, []),
                                        "last_activity_at": last[i.id].isoformat() + "Z" if last.get(i.id) else None,
                                        "published_courses": v.course_count if v else 0, "published_version_number": v.version_number if v else None}))
    return out


def admin_view(u: User) -> dict:
    return {"id": u.id, "full_name": u.full_name, "email": u.email, "is_active": u.is_active, "is_demo": u.is_demo,
            "status": "invited" if u.email_verified_at is None else ("active" if u.is_active else "inactive"),
            "designation": u.admin_profile.designation if u.admin_profile else None,
            "created_at": u.created_at.isoformat() + "Z", "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None}


def _invite(db: Session, actor: User, inst: Institution, admin: User) -> str:
    try:
        return send_admin_invitation(db, admin, inst.name, actor.full_name or "The platform administrator")
    except mailer.EmailDeliveryError as exc:
        db.rollback()
        raise HTTPException(503, str(exc))


@router.get("/platform/institutions/{institution_id}")
def institution_detail(institution_id: int, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    """Everything the super admin needs about one college: details, administrators, data/model status, activity."""
    inst = _get(db, actor, institution_id)
    admins = db.scalars(select(User).join(Role).where(User.institution_id == inst.id, Role.name == ROLE_COLLEGE_ADMIN).order_by(User.id)).all()
    students = db.scalar(select(func.count()).select_from(User).join(Role).where(User.institution_id == inst.id, Role.name == ROLE_STUDENT)) or 0
    application = db.scalar(select(CollegeRegistrationRequest).where(CollegeRegistrationRequest.institution_id == inst.id))
    overview = colleges_overview(actor, db, only_id=inst.id)
    activity = platform_audit(inst.id, None, 15, actor, db)
    return {**institution_view(inst, {"student_count": students, "last_activity_at": activity[0]["created_at"] if activity else None}),
            "admins": [admin_view(a) for a in admins], "status_overview": overview["colleges"][0] if overview["colleges"] else None,
            "application": _request_view(application) if application else None, "recent_activity": activity}


@router.post("/platform/institutions", status_code=201)
def create_approved(body: InstitutionCreate, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    """Add a college directly (no public registration needed). It is active at once; its administrator is invited by email
    to choose their own password, so the super admin never sees or sets it."""
    forbid_demo(actor)
    inst, admin = create_college(db, name=body.institution_name, domains=body.allowed_email_domains, admin_name=body.admin_full_name,
                                 admin_email=body.admin_email, password_hash=None, designation=body.designation, website=body.website,
                                 institution_type=body.institution_type, country=body.country, address=body.address,
                                 configuration={"require_student_id": body.require_student_id})
    mode = _invite(db, actor, inst, admin)
    audit.record(db, "institution.created_by_platform", institution_id=inst.id, user_id=actor.id, entity_type="institution",
                 entity_id=inst.id, details={"institution_name": inst.name, "invited_admin": admin.email})
    db.commit()
    return {**institution_view(inst), "admin": admin_view(admin), "invitation_delivery": mode}


@router.post("/platform/institutions/{institution_id}/admins", status_code=201)
def invite_admin(institution_id: int, body: AdminInvite, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    """Assign an additional or replacement College Admin. They receive an invitation to choose a password."""
    inst = _get(db, actor, institution_id)
    ensure_may_modify(actor, inst)
    if inst.status == "rejected":
        raise HTTPException(409, "Administrators cannot be added to a rejected college")
    domain = body.email.rsplit("@", 1)[-1].lower()
    if domain not in inst.allowed_email_domains:
        raise HTTPException(422, f"Use an email at one of {inst.name}'s domains: " + ", ".join("@" + d for d in inst.allowed_email_domains))
    admin = add_college_admin(db, inst, name=body.full_name, email=body.email, designation=body.designation)
    mode = _invite(db, actor, inst, admin)
    audit.record(db, "college_admin.invited", institution_id=inst.id, user_id=actor.id, entity_type="user", entity_id=admin.id,
                 details={"email": admin.email})
    db.commit()
    return {**admin_view(admin), "invitation_delivery": mode}


@router.post("/platform/admins/{user_id}/resend-invitation")
def resend_invitation(user_id: int, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    admin = db.scalar(select(User).join(Role).where(User.id == user_id, Role.name == ROLE_COLLEGE_ADMIN))
    if admin is None or (actor.is_demo and not admin.is_demo):
        raise HTTPException(404, "Administrator not found")
    ensure_may_modify(actor, admin.institution)
    if admin.email_verified_at is not None:
        raise HTTPException(409, "This administrator has already activated their account")
    mode = _invite(db, actor, admin.institution, admin)
    audit.record(db, "college_admin.invitation_resent", institution_id=admin.institution_id, user_id=actor.id, entity_type="user", entity_id=admin.id)
    db.commit()
    return {"status": "sent", "invitation_delivery": mode}


def _set_status(db: Session, actor: User, institution_id: int, new_status: str, allowed_from: tuple[str, ...], reason: str | None) -> dict:
    inst = _get(db, actor, institution_id)
    ensure_may_modify(actor, inst)
    if inst.status not in allowed_from:
        raise HTTPException(409, f"A college that is '{inst.status}' cannot be changed to '{new_status}'")
    inst.status = new_status
    if new_status == "approved" and inst.approved_at is None:
        inst.approved_at = utcnow()
    audit.record(db, f"institution.{new_status}", institution_id=inst.id, user_id=actor.id, entity_type="institution",
                 entity_id=inst.id, details={"reason": reason} if reason else None)
    db.commit()
    return institution_view(inst)


@router.post("/platform/institutions/{institution_id}/approve")
def activate(institution_id: int, body: DecisionBody | None = None, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    return _set_status(db, actor, institution_id, "approved", ("pending", "suspended", "rejected"), body.reason if body else None)


@router.post("/platform/institutions/{institution_id}/reject")
def reject_institution(institution_id: int, body: DecisionBody | None = None, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    return _set_status(db, actor, institution_id, "rejected", ("pending",), body.reason if body else None)


@router.post("/platform/institutions/{institution_id}/suspend")
def suspend(institution_id: int, body: DecisionBody | None = None, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    return _set_status(db, actor, institution_id, "suspended", ("approved",), body.reason if body else None)


@router.patch("/platform/institutions/{institution_id}")
def update_institution(institution_id: int, body: InstitutionUpdate, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    inst = _get(db, actor, institution_id)
    ensure_may_modify(actor, inst)
    if body.name:
        if name_taken(db, body.name, exclude_id=inst.id):
            raise HTTPException(409, "Another college already uses this name")
        inst.name = body.name.strip()
    if body.allowed_email_domains is not None:
        taken = domains_taken(db, body.allowed_email_domains, exclude_institution_id=inst.id)
        if taken:
            raise HTTPException(409, f"These domains belong to another college: {', '.join(taken)}")
        inst.allowed_email_domains = body.allowed_email_domains
    if body.require_student_id is not None:
        inst.configuration = {**(inst.configuration or {}), "require_student_id": body.require_student_id}
    for field in ("institution_type", "website", "country", "address"):
        value = getattr(body, field)
        if value is not None:
            setattr(inst, field, value.strip() or None if isinstance(value, str) else value)
    audit.record(db, "institution.updated", institution_id=inst.id, user_id=actor.id, entity_type="institution", entity_id=inst.id,
                 details=body.model_dump(exclude_none=True))
    db.commit()
    return institution_view(inst)


# --------------------------------------------------- registration requests


def _request_view(r: CollegeRegistrationRequest) -> dict:
    return {"id": r.id, "status": r.status, "institution_name": r.institution_name, "institution_type": r.institution_type,
            "website": r.website, "address": r.address, "city": r.city,
            "country": r.country, "allowed_email_domains": r.allowed_email_domains, "admin_full_name": r.admin_full_name,
            "admin_email": r.admin_email, "designation": r.designation, "phone": r.phone, "verification_notes": r.verification_notes,
            "email_verified": r.email_verified_at is not None, "review_reason": r.review_reason, "institution_id": r.institution_id,
            "created_at": r.created_at.isoformat() + "Z", "reviewed_at": r.reviewed_at.isoformat() + "Z" if r.reviewed_at else None}


@router.get("/platform/registration-requests")
def registration_requests(status: str | None = Query(default=None), actor: User = Depends(require_super_admin),
                          db: Session = Depends(get_db)) -> dict:
    if actor.is_demo:
        return {"items": [], "restricted": True,
                "message": "Demo session: applications from real colleges are hidden. Approval and rejection are disabled."}
    q = select(CollegeRegistrationRequest).where(CollegeRegistrationRequest.status != "email_unverified")
    if status:
        q = q.where(CollegeRegistrationRequest.status == status)
    rows = db.scalars(q.order_by(CollegeRegistrationRequest.status != "pending", CollegeRegistrationRequest.created_at.desc()).limit(500)).all()
    return {"items": [_request_view(r) for r in rows], "restricted": False}


def _pending_request(db: Session, request_id: int) -> CollegeRegistrationRequest:
    req = db.get(CollegeRegistrationRequest, request_id)
    if req is None or req.status == "email_unverified":
        raise HTTPException(404, "Application not found")
    if req.status != "pending":
        raise HTTPException(409, f"This application has already been {req.status}.")
    return req


@router.post("/platform/registration-requests/{request_id}/approve")
def approve_request(request_id: int, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    forbid_demo(actor, "Demo sessions cannot approve college applications.")
    req = _pending_request(db, request_id)
    inst, admin = create_college(db, name=req.institution_name, domains=req.allowed_email_domains, admin_name=req.admin_full_name,
                                 admin_email=req.admin_email, password_hash=req.password_hash, designation=req.designation,
                                 phone=req.phone, website=req.website, institution_type=req.institution_type, country=req.country,
                                 address=req.address or (req.city or None))
    req.status, req.reviewed_by, req.reviewed_at, req.institution_id = "approved", actor.id, utcnow(), inst.id
    audit.record(db, "college.registration_approved", institution_id=inst.id, user_id=actor.id,
                 entity_type="college_registration_request", entity_id=req.id, details={"institution_name": inst.name, "admin_user_id": admin.id})
    db.commit()
    return {"request": _request_view(req), "institution": institution_view(inst)}


@router.post("/platform/registration-requests/{request_id}/reject")
def reject_request(request_id: int, body: DecisionBody | None = None, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    forbid_demo(actor, "Demo sessions cannot reject college applications.")
    req = _pending_request(db, request_id)
    req.status, req.reviewed_by, req.reviewed_at = "rejected", actor.id, utcnow()
    req.review_reason = body.reason if body else None
    audit.record(db, "college.registration_rejected", user_id=actor.id, entity_type="college_registration_request", entity_id=req.id,
                 details={"institution_name": req.institution_name, "reason": req.review_reason})
    db.commit()
    return _request_view(req)


# ----------------------------------------------------------- accounts


@router.get("/platform/admins")
def college_admins(actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> list[dict]:
    q = scoped(select(User, Institution).join(Role).join(Institution, User.institution_id == Institution.id).where(Role.name == ROLE_COLLEGE_ADMIN), actor)
    return [{"id": u.id, "full_name": u.full_name, "email": u.email, "is_active": u.is_active, "is_demo": u.is_demo,
             "designation": u.admin_profile.designation if u.admin_profile else None, "institution": {"id": i.id, "name": i.name, "status": i.status},
             "created_at": u.created_at.isoformat() + "Z", "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None}
            for u, i in db.execute(q.order_by(Institution.name, User.full_name)).all()]


@router.patch("/platform/admins/{user_id}")
def set_admin_active(user_id: int, body: ActiveBody, actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).join(Role).where(User.id == user_id, Role.name == ROLE_COLLEGE_ADMIN))
    if user is None or (actor.is_demo and not user.is_demo):
        raise HTTPException(404, "Administrator not found")
    ensure_may_modify(actor, user.institution)
    user.is_active = body.is_active
    if not body.is_active:
        revoke_all_sessions(db, user.id, "deactivated")
    audit.record(db, "college_admin.activated" if body.is_active else "college_admin.deactivated", institution_id=user.institution_id,
                 user_id=actor.id, entity_type="user", entity_id=user.id)
    db.commit()
    return {"id": user.id, "is_active": user.is_active}


@router.get("/platform/users")
def users_overview(search: str | None = Query(default=None, max_length=100), role: str | None = Query(default=None),
                   institution_id: int | None = None, page: int = Query(default=1, ge=1), page_size: int = Query(default=50, ge=1, le=200),
                   actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    q = select(User).join(Role).outerjoin(Institution, User.institution_id == Institution.id)
    if actor.is_demo:
        q = q.where(User.is_demo.is_(True))
    if role:
        q = q.where(Role.name == role)
    if institution_id:
        q = q.where(User.institution_id == institution_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(User.full_name.like(like), User.email.like(like)))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    by_role = dict(db.execute(scoped(select(Role.name, func.count()).select_from(User).join(Role), actor, User.is_demo).group_by(Role.name)).all())
    return {"total": total, "page": page, "page_size": page_size, "counts_by_role": by_role,
            "items": [{"id": u.id, "full_name": u.full_name, "email": u.email, "role": u.role_name, "is_active": u.is_active,
                       "is_demo": u.is_demo, "email_verified": u.email_verified_at is not None,
                       "institution": u.institution.name if u.institution else None,
                       "created_at": u.created_at.isoformat() + "Z",
                       "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None} for u in rows]}


# ---------------------------------------------------- platform-wide status


@router.get("/platform/overview")
def colleges_overview(actor: User = Depends(require_super_admin), db: Session = Depends(get_db), only_id: int | None = None) -> dict:
    """Dataset, retrieval-index and model status of every college, without signing in to each one."""
    ollama = ollama_status_from_thread()
    installed = ollama.get("models", [])
    s = get_settings()
    rows = []
    q = scoped(select(Institution).where(Institution.status != "rejected"), actor)
    if only_id is not None:
        q = q.where(Institution.id == only_id)
    for inst in db.scalars(q.order_by(Institution.name)):
        published = db.get(DatasetVersion, inst.published_version_id) if inst.published_version_id else None
        latest = db.scalar(select(DatasetVersion).where(DatasetVersion.institution_id == inst.id).order_by(DatasetVersion.version_number.desc()))
        indexing = db.scalar(select(func.count()).select_from(DatasetVersion).where(DatasetVersion.institution_id == inst.id,
                                                                                    DatasetVersion.publication_status == "indexing")) or 0
        index_state, vectors = "no_dataset", 0
        if published is not None:
            try:
                vectors = embedding_service.version_vector_count(inst.id, published.id)
                index_state = "ready" if vectors == published.course_count else "incomplete"
            except Exception:
                index_state = "error"
        adapter = db.scalar(select(AdapterVersion).where(AdapterVersion.institution_id == inst.id, AdapterVersion.is_active.is_(True)))
        training = db.scalar(select(func.count()).select_from(AdapterVersion).where(AdapterVersion.institution_id == inst.id,
                                                                                    AdapterVersion.status.in_(("queued", "training", "merging")))) or 0
        freshness = None
        if adapter is not None:
            freshness = "current" if published and adapter.trained_dataset_version_id == published.id else "outdated"
        rows.append({
            "institution": {"id": inst.id, "name": inst.name, "status": inst.status, "is_demo": inst.is_demo},
            "dataset": {"published_version_number": published.version_number if published else None,
                        "course_count": published.course_count if published else 0,
                        "validation_status": published.validation_status if published else None,
                        "latest_version_number": latest.version_number if latest else None,
                        "latest_status": latest.publication_status if latest else None, "indexing": indexing},
            "index": {"status": index_state, "vectors": vectors},
            "adapter": {"version_number": adapter.version_number if adapter else None, "freshness": freshness,
                        "model": adapter.ollama_model_name if adapter else None,
                        "installed": bool(adapter and model_installed(installed, adapter.ollama_model_name or "")), "training": training},
        })
    return {"colleges": rows, "base_model": s.base_model_name, "embedding_model": s.embedding_model_name,
            "ollama_reachable": ollama.get("reachable", False),
            "base_model_installed": ollama.get("reachable", False) and model_installed(installed, s.base_model_name)}


@router.get("/platform/audit")
def platform_audit(institution_id: int | None = None, action: str | None = Query(default=None, max_length=80),
                   limit: int = Query(default=200, ge=1, le=1000), actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> list[dict]:
    q = select(AuditLog, Institution.name).outerjoin(Institution, AuditLog.institution_id == Institution.id)
    if actor.is_demo:
        q = q.where(Institution.is_demo.is_(True))
    if institution_id:
        q = q.where(AuditLog.institution_id == institution_id)
    if action:
        q = q.where(AuditLog.action.like(f"{action}%"))
    rows = db.execute(q.order_by(AuditLog.id.desc()).limit(limit)).all()
    ids = {a.user_id for a, _ in rows if a.user_id}
    names = dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all()) if ids else {}
    return [{"id": a.id, "action": a.action, "institution_id": a.institution_id, "institution": iname, "user": names.get(a.user_id),
             "entity_type": a.entity_type, "entity_id": a.entity_id, "details": a.details, "created_at": a.created_at.isoformat() + "Z"}
            for a, iname in rows]


@router.get("/platform/status")
def platform_status(actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    db_ok, db_info = check_database()
    ollama = ollama_status_from_thread()
    try:
        chroma = {"ok": True, "collections": len(embedding_service.chroma_client().list_collections()), "path": str(s.chroma_path)}
    except Exception as exc:
        chroma = {"ok": False, "error": str(exc)[:200]}
    by_status = dict(db.execute(scoped(select(Institution.status, func.count()), actor).group_by(Institution.status)).all())
    pending = 0 if actor.is_demo else db.scalar(select(func.count()).select_from(CollegeRegistrationRequest)
                                               .where(CollegeRegistrationRequest.status == "pending")) or 0
    mem = psutil.virtual_memory()
    recent = platform_audit(None, None, 15, actor, db)
    return {
        "database": {"ok": db_ok, "info": db_info},
        "ollama": {**ollama, "base_model": s.base_model_name, "embedding_model": s.embedding_model_name,
                   "base_model_installed": model_installed(ollama["models"], s.base_model_name),
                   "embedding_model_installed": model_installed(ollama["models"], s.embedding_model_name)},
        "vector_store": chroma,
        "system": {"cpu_percent": psutil.cpu_percent(interval=0.2), "cpu_count": psutil.cpu_count(),
                   "ram_total_gb": round(mem.total / 1e9, 1), "ram_used_percent": mem.percent},
        "counts": {"institutions": by_status, "pending_applications": pending,
                   "users": db.scalar(scoped(select(func.count()).select_from(User), actor, User.is_demo)),
                   "courses": db.scalar(select(func.count()).select_from(Course).join(Institution, Course.institution_id == Institution.id)
                                        .where(Institution.is_demo.is_(True) if actor.is_demo else true())),
                   "chat_messages": db.scalar(select(func.count()).select_from(ChatMessage).join(Institution, ChatMessage.institution_id == Institution.id)
                                              .where(Institution.is_demo.is_(True) if actor.is_demo else true()))},
        "recent_activity": recent,
    }


# ------------------------------------------------------------ demo environment


def demo_summary(db: Session) -> dict:
    insts = db.scalars(select(Institution).where(Institution.is_demo.is_(True))).all()
    accounts = db.execute(select(User.email, Role.name, User.is_active, Institution.name).join(Role)
                          .outerjoin(Institution, User.institution_id == Institution.id).where(User.is_demo.is_(True)).order_by(Role.name)).all()
    return {"enabled": get_settings().demo_access_enabled,
            "colleges": [{"id": i.id, "name": i.name, "status": i.status, "baseline": bool((i.configuration or {}).get("demo_baseline"))} for i in insts],
            "accounts": [{"email": e, "role": r, "is_active": a, "institution": n} for e, r, a, n in accounts]}


@router.get("/platform/demo")
def demo_environment(_: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    return demo_summary(db)


def reset_demo(db: Session) -> dict:
    """Return every demo college to its recorded baseline: demo chats, extra students and extra dataset versions are removed."""
    removed = {"chat_sessions": 0, "users": 0, "dataset_versions": 0}
    for inst in db.scalars(select(Institution).where(Institution.is_demo.is_(True))):
        baseline = (inst.configuration or {}).get("demo_baseline")
        if not baseline:
            continue
        demo_user_ids = select(User.id).where(User.is_demo.is_(True))
        removed["chat_sessions"] += db.execute(delete(ChatSession).where(ChatSession.institution_id == inst.id,
                                                                         ChatSession.user_id.in_(demo_user_ids))).rowcount or 0
        # Only accounts created inside demo sessions are removed; people who registered themselves are kept.
        extra_users = db.scalars(select(User).where(User.institution_id == inst.id, User.is_demo.is_(True),
                                                    User.id.not_in(baseline["user_ids"]))).all()
        for u in extra_users:
            db.delete(u)
        removed["users"] += len(extra_users)
        for u in db.scalars(select(User).where(User.id.in_(baseline["user_ids"]))):
            u.is_active = True
        extra_versions = db.scalars(select(DatasetVersion).where(DatasetVersion.institution_id == inst.id,
                                                                 DatasetVersion.id.not_in(baseline["version_ids"]))).all()
        inst.published_version_id = baseline["published_version_id"]
        inst.status = "approved"
        inst.allowed_email_domains = baseline["domains"]
        inst.configuration = {**(inst.configuration or {}), "require_student_id": baseline.get("require_student_id", False)}
        db.flush()
        for v in extra_versions:
            embedding_service.delete_version(inst.id, v.id)
            invalidate_cache(inst.id, v.id)
            db.delete(v)
        removed["dataset_versions"] += len(extra_versions)
        db.execute(delete(DatasetUpload).where(DatasetUpload.institution_id == inst.id, DatasetUpload.id.not_in(baseline["upload_ids"])))
        for v in db.scalars(select(DatasetVersion).where(DatasetVersion.institution_id == inst.id)):
            v.publication_status = "published" if v.id == inst.published_version_id else ("archived" if v.publication_status == "published" else v.publication_status)
        db.execute(delete(AdapterVersion).where(AdapterVersion.institution_id == inst.id, AdapterVersion.id.not_in(baseline["adapter_ids"])))
    return removed


@router.post("/platform/demo/reset")
def reset_demo_endpoint(actor: User = Depends(require_super_admin), db: Session = Depends(get_db)) -> dict:
    removed = reset_demo(db)
    audit.record(db, "demo.reset", user_id=actor.id, details=removed)
    db.commit()
    return {"status": "reset", "removed": removed, **demo_summary(db)}

