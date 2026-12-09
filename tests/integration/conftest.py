"""Integration fixtures: a throwaway MySQL database (DB_TEST_NAME), a temporary vector store,
upload folder and email outbox, and helpers that drive the real sign-up flows."""
from __future__ import annotations

import re

import httpx
import pytest
from sqlalchemy import create_engine, text

from shared.config import get_settings

SUPER_EMAIL, SUPER_PASSWORD = "root.admin@platform-tests.org", "Platform-pass-123"


def mysql_available() -> bool:
    try:
        engine = create_engine(get_settings().database_url(with_db=False))
        with engine.connect():
            pass
        engine.dispose()
        return True
    except Exception:
        return False


def ollama_available() -> bool:
    try:
        return httpx.get(f"{get_settings().ollama_base_url}/api/tags", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    if not mysql_available():
        pytest.skip("MySQL not reachable with the .env credentials")
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient

    from backend.app.core import mailer
    from backend.app.database import connection
    from shared import embedding_service
    from shared.config import BASE_DIR

    s = get_settings()
    name = s.db_test_name
    assert name != s.db_name, "DB_TEST_NAME must differ from DB_NAME"
    admin_engine = create_engine(s.database_url(with_db=False))
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS `{name}`"))
        conn.commit()
    s.db_name_override = name
    s.chroma_persist_dir = str(tmp_path_factory.mktemp("chroma"))
    s.upload_dir = str(tmp_path_factory.mktemp("uploads"))
    s.superadmin_email, s.superadmin_password = SUPER_EMAIL, SUPER_PASSWORD
    s.email_mode, s.demo_access_enabled = "outbox", True
    mailer.OUTBOX_DIR = tmp_path_factory.mktemp("outbox")
    connection.reset_engine()
    embedding_service.reset_chroma()
    command.upgrade(Config(str(BASE_DIR / "alembic.ini")), "head")
    from backend.main import app

    with TestClient(app) as c:
        yield c
    connection.reset_engine()
    embedding_service.reset_chroma()
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS `{name}`"))
        conn.commit()
    admin_engine.dispose()
    s.db_name_override = None


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from backend.app.core import rate_limit

    rate_limit.reset()
    yield


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, email, password, portal=None) -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": password, "portal": portal})
    assert r.status_code == 200, r.text
    return bearer(r.json()["access_token"])


def outbox_code(email: str) -> str:
    from backend.app.core.mailer import latest_outbox_message

    body = latest_outbox_message(email)
    assert body, f"no email to {email} in the outbox"
    return re.search(r"\b(\d{6})\b", body).group(1)


def outbox_reset_token(email: str) -> str:
    from backend.app.core.mailer import latest_outbox_message

    return re.search(r"token=([A-Za-z0-9_\-]+)", latest_outbox_message(email)).group(1)


def apply_college(client, name: str, domain: str, admin_email: str | None = None, password: str = "Campus-key-123") -> int:
    """College admin application + email verification. Returns the request id."""
    admin_email = admin_email or f"admin@{domain}"
    r = client.post("/api/auth/register/college-admin", json={
        "admin_full_name": f"{name} Registrar", "designation": "Registrar", "email": admin_email, "password": password,
        "institution_name": name, "institution_type": "University", "website": f"https://www.{domain}", "country": "Testland",
        "address": "1 University Avenue, Springfield", "allowed_email_domains": [domain]})
    assert r.status_code == 201, r.text
    v = client.post("/api/auth/verify-email", json={"email": admin_email, "code": outbox_code(admin_email), "purpose": "college_admin"})
    assert v.status_code == 200 and v.json()["status"] == "pending_review", v.text
    return r.json()["request_id"]


def register_student(client, institution_id: int, email: str, password: str = "Learner-key-1", **extra) -> dict:
    r = client.post("/api/auth/register/student", json={"institution_id": institution_id, "full_name": "Test Student",
                                                         "email": email, "password": password, **extra})
    assert r.status_code == 201, r.text
    v = client.post("/api/auth/verify-email", json={"email": email, "code": outbox_code(email), "purpose": "student"})
    assert v.status_code == 200, v.text
    return bearer(v.json()["access_token"])


@pytest.fixture(scope="session")
def root(client):
    return login(client, SUPER_EMAIL, SUPER_PASSWORD, "super_admin")


@pytest.fixture(scope="session")
def world(client, root):
    """Two approved colleges, each with an admin and a verified student, created through the real flows."""
    out = {"root": root}
    for key, name, domain in (("a", "Alpha College", "alpha-college.edu"), ("b", "Beta University", "beta-university.edu")):
        req_id = apply_college(client, name, domain)
        r = client.post(f"/api/platform/registration-requests/{req_id}/approve", headers=root)
        assert r.status_code == 200, r.text
        inst_id = r.json()["institution"]["id"]
        out[key] = {"id": inst_id, "domain": domain,
                    "admin": login(client, f"admin@{domain}", "Campus-key-123", "college_admin"),
                    "student": register_student(client, inst_id, f"student@{domain}")}
    return out
