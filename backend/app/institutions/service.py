"""Creating colleges and their administrators. Used by request approval, direct creation and seeding."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.database.models import (ROLE_COLLEGE_ADMIN, CollegeAdminProfile, CollegeEmailDomain, Institution,
                                         ModelConfiguration, Role, User, utcnow)
from shared.config import get_settings

_DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
# Public mailbox providers cannot identify a college.
PUBLIC_EMAIL_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
                        "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "mail.com", "yandex.com", "zoho.com", "msn.com"}


def clean_domains(domains: list[str]) -> list[str]:
    cleaned: list[str] = []
    for d in domains:
        d = d.strip().lower().lstrip("@")
        if not d:
            continue
        if not _DOMAIN_RE.match(d):
            raise ValueError(f"'{d}' is not a valid email domain")
        if d in PUBLIC_EMAIL_DOMAINS:
            raise ValueError(f"'{d}' is a public email provider and cannot identify a college")
        if d not in cleaned:
            cleaned.append(d)
    if not cleaned:
        raise ValueError("At least one email domain is required")
    return cleaned


InstitutionType = Literal["University", "College", "Community college", "Institute of technology", "School of medicine",
                          "Business school", "Other"]


def clean_website(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    host = re.sub(r"^https?://", "", url, flags=re.I).split("/")[0].split(":")[0].lower()
    if not _DOMAIN_RE.match(host):
        raise ValueError("Enter the college's official website, e.g. https://www.college.edu")
    return url


def email_domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower()


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:70] or "institution"


def name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    q = select(Institution.id).where(func.lower(Institution.name) == name.strip().lower())
    if exclude_id is not None:
        q = q.where(Institution.id != exclude_id)
    return db.scalar(q) is not None


def domains_taken(db: Session, domains: list[str], exclude_institution_id: int | None = None) -> list[str]:
    q = select(CollegeEmailDomain.domain).where(CollegeEmailDomain.domain.in_(domains))
    if exclude_institution_id is not None:
        q = q.where(CollegeEmailDomain.institution_id != exclude_institution_id)
    return list(db.scalars(q))


def check_new_college(db: Session, name: str, domains: list[str], admin_email: str) -> None:
    """Duplicate-college and duplicate-administrator checks shared by registration and approval."""
    if name_taken(db, name):
        raise HTTPException(409, "A college with this name is already registered")
    taken = domains_taken(db, domains)
    if taken:
        raise HTTPException(409, f"These email domains already belong to a registered college: {', '.join(taken)}")
    if db.scalar(select(User.id).where(User.email == admin_email.lower())):
        raise HTTPException(409, "An account with this email already exists")


def add_college_admin(db: Session, inst: Institution, *, name: str, email: str, designation: str | None = None,
                      phone: str | None = None, password_hash: str | None = None) -> User:
    """Create a College Admin of `inst`.

    With a password hash (an approved application, where the applicant chose and verified it) the account is usable
    at once. Without one the account is *invited*: it has a random unusable password and an unverified email until
    the person accepts the emailed invitation and chooses a password.
    """
    from backend.app.auth.security import hash_password, new_token

    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    role = db.scalar(select(Role).where(Role.name == ROLE_COLLEGE_ADMIN))
    invited = password_hash is None
    admin = User(institution_id=inst.id, role_id=role.id, email=email, full_name=name.strip(),
                 password_hash=password_hash or hash_password(new_token()), email_verified_at=None if invited else utcnow(),
                 is_demo=False)  # demo accounts are only provisioned by manage.py setup-demo
    db.add(admin)
    db.flush()
    db.add(CollegeAdminProfile(user_id=admin.id, institution_id=inst.id, designation=designation, phone=phone))
    db.flush()
    return admin


def create_college(db: Session, *, name: str, domains: list[str], admin_name: str, admin_email: str, password_hash: str | None,
                   designation: str | None = None, phone: str | None = None, website: str | None = None,
                   institution_type: str | None = None, country: str | None = None, address: str | None = None,
                   status: str = "approved", is_demo: bool = False, configuration: dict | None = None) -> tuple[Institution, User]:
    """Create an active college with its first administrator (password_hash=None creates an invited administrator)."""
    check_new_college(db, name, domains, admin_email)
    slug, n = slugify(name), 1
    base_slug = slug
    while db.scalar(select(Institution.id).where(Institution.slug == slug)):
        n += 1
        slug = f"{base_slug}-{n}"
    s = get_settings()
    inst = Institution(name=name.strip(), slug=slug, status=status, is_demo=is_demo, website=website, institution_type=institution_type,
                       country=country, address=address, configuration=configuration or {},
                       approved_at=utcnow() if status == "approved" else None)
    inst.allowed_email_domains = domains
    db.add(inst)
    db.flush()
    admin = add_college_admin(db, inst, name=admin_name, email=admin_email, designation=designation, phone=phone,
                              password_hash=password_hash)
    db.add(ModelConfiguration(institution_id=inst.id, base_model=s.base_model_name, embedding_model=s.embedding_model_name,
                              default_architecture="rag", temperature=s.llm_temperature, max_generation_tokens=s.max_generation_tokens,
                              context_length=s.context_length, retrieval_top_k=s.retrieval_top_k))
    db.flush()
    return inst, admin
