"""Authentication and onboarding acceptance tests (numbers match the specification's list).

Everything goes through the real API and a real MySQL test database; email is read from
the development outbox, so the verification and reset flows are exercised end to end.
"""
from __future__ import annotations

import argparse
import importlib.util

import pytest

from shared.config import BASE_DIR
from tests.integration.conftest import (apply_college, bearer, login, outbox_code, outbox_reset_token, register_student)

pytestmark = [pytest.mark.integration]


def _cookie(client) -> str | None:
    return client.cookies.get("aa_refresh")


# 1 + 2 ---------------------------------------------------------------------------


def test_01_student_registers_with_permitted_domain_after_email_verification(client, world):
    email = "new.student@alpha-college.edu"
    r = client.post("/api/auth/register/student", json={"institution_id": world["a"]["id"], "full_name": "New Student",
                                                         "email": email, "password": "Strong-pass-42"})
    assert r.status_code == 201 and r.json()["status"] == "verification_required"
    assert r.json()["delivery"] == "outbox" and "delivery_note" in r.json()
    # cannot sign in before verifying
    blocked = client.post("/api/auth/login", json={"email": email, "password": "Strong-pass-42"})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "email_not_verified"
    wrong = client.post("/api/auth/verify-email", json={"email": email, "code": "000000" if outbox_code(email) != "000000" else "111111", "purpose": "student"})
    assert wrong.status_code == 400
    v = client.post("/api/auth/verify-email", json={"email": email, "code": outbox_code(email), "purpose": "student"})
    assert v.status_code == 200
    me = client.get("/api/auth/me", headers=bearer(v.json()["access_token"])).json()
    assert me["role"] == "student" and me["institution"]["id"] == world["a"]["id"] and me["email_verified"]


def test_02_unauthorised_domain_rejected(client, world):
    for email in ("someone@beta-university.edu", "someone@gmail.com", "someone@alpha-college.edu.evil.com"):
        r = client.post("/api/auth/register/student", json={"institution_id": world["a"]["id"], "full_name": "X Y",
                                                             "email": email, "password": "Strong-pass-42"})
        assert r.status_code == 422, email


def test_password_policy_and_student_id_requirement(client, world, root):
    weak = client.post("/api/auth/register/student", json={"institution_id": world["b"]["id"], "full_name": "Weak Pw",
                                                           "email": "weak@beta-university.edu", "password": "password"})
    assert weak.status_code == 422
    assert client.patch(f"/api/platform/institutions/{world['b']['id']}", json={"require_student_id": True}, headers=root).status_code == 200
    missing = client.post("/api/auth/register/student", json={"institution_id": world["b"]["id"], "full_name": "No Id",
                                                              "email": "noid@beta-university.edu", "password": "Strong-pass-42"})
    assert missing.status_code == 422 and "student ID" in missing.json()["detail"]
    h = register_student(client, world["b"]["id"], "withid@beta-university.edu", student_number="B-1001")
    assert client.get("/api/auth/me", headers=h).json()["student_number"] == "B-1001"
    dup = client.post("/api/auth/register/student", json={"institution_id": world["b"]["id"], "full_name": "Dup Id",
                                                          "email": "dupid@beta-university.edu", "password": "Strong-pass-42", "student_number": "B-1001"})
    assert dup.status_code == 409
    client.patch(f"/api/platform/institutions/{world['b']['id']}", json={"require_student_id": False}, headers=root)


# 3 ---------------------------------------------------------------------------------


def test_03_student_signs_in_to_student_portal_only(client, world):
    h = login(client, "student@alpha-college.edu", "Learner-key-1", "student")
    assert client.get("/api/catalog/summary", headers=h).status_code in (200,)
    wrong = client.post("/api/auth/login", json={"email": "student@alpha-college.edu", "password": "Learner-key-1", "portal": "college_admin"})
    assert wrong.status_code == 403 and wrong.json()["detail"]["code"] == "wrong_portal" and wrong.json()["detail"]["role"] == "student"


# 4 + 5 + 6 + 7 -----------------------------------------------------------------------


def test_04_to_07_college_admin_application_lifecycle(client, root, world):
    email = "registrar@gamma-institute.edu"
    req_id = apply_college(client, "Gamma Institute", "gamma-institute.edu", admin_email=email, password="Orchard-key-77")
    # 5: no account exists until approval, and the application is visible as pending
    pending = client.post("/api/auth/login", json={"email": email, "password": "Orchard-key-77", "portal": "college_admin"})
    assert pending.status_code == 403 and pending.json()["detail"]["code"] == "registration_pending"
    reqs = client.get("/api/platform/registration-requests?status=pending", headers=root).json()["items"]
    assert any(r["id"] == req_id and r["email_verified"] for r in reqs)
    # duplicate application for the same college or domain is refused
    dup = client.post("/api/auth/register/college-admin", json={
        "admin_full_name": "Other Person", "designation": "Dean", "email": "dean@gamma-institute.edu", "password": "Quartz-key-77",
        "institution_name": "Gamma Institute", "institution_type": "College", "website": "gamma-institute.edu", "country": "Testland",
        "address": "2 Campus Road", "allowed_email_domains": ["gamma-institute.edu"]})
    assert dup.status_code == 409
    # only a super admin can approve
    assert client.post(f"/api/platform/registration-requests/{req_id}/approve", headers=world["a"]["admin"]).status_code == 403
    # 6: approve
    r = client.post(f"/api/platform/registration-requests/{req_id}/approve", headers=root)
    assert r.status_code == 200
    gamma_id = r.json()["institution"]["id"]
    assert client.post(f"/api/platform/registration-requests/{req_id}/approve", headers=root).status_code == 409
    # 7: the approved admin signs in and manages only their own college
    h = login(client, email, "Orchard-key-77", "college_admin")
    me = client.get("/api/auth/me", headers=h).json()
    assert me["role"] == "college_admin" and me["institution"]["id"] == gamma_id and me["designation"] == "Registrar"
    assert client.get("/api/admin/dashboard", headers=h).json()["institution"]["id"] == gamma_id
    students = client.get("/api/admin/students", headers=h).json()
    assert students == []  # nobody from Alpha or Beta
    # a domain owned by another college cannot be claimed
    assert client.patch("/api/admin/institution", json={"allowed_email_domains": ["alpha-college.edu"]}, headers=h).status_code == 409


def test_rejected_application(client, root):
    req_id = apply_college(client, "Delta School", "delta-school.edu", password="Review-key-77")
    r = client.post(f"/api/platform/registration-requests/{req_id}/reject", json={"reason": "Could not verify"}, headers=root)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert client.post("/api/auth/login", json={"email": "admin@delta-school.edu", "password": "Review-key-77"}).status_code == 401


# 8 + 9 + 10 -------------------------------------------------------------------------


def test_08_super_admin_platform_dashboard(client, root):
    for path in ("/api/platform/status", "/api/platform/overview", "/api/platform/institutions", "/api/platform/admins",
                 "/api/platform/users", "/api/platform/audit", "/api/platform/demo"):
        assert client.get(path, headers=root).status_code == 200, path
    overview = client.get("/api/platform/overview", headers=root).json()
    assert {c["institution"]["name"] for c in overview["colleges"]} >= {"Alpha College", "Beta University"}
    # the super admin cannot sign in through the student form
    wrong = client.post("/api/auth/login", json={"email": "root.admin@platform-tests.org", "password": "Platform-pass-123", "portal": "student"})
    assert wrong.status_code == 403


def test_09_student_cannot_use_admin_endpoints(client, world):
    s = world["a"]["student"]
    for method, path in (("get", "/api/admin/dashboard"), ("get", "/api/admin/students"), ("get", "/api/datasets/versions"),
                         ("post", "/api/models/adapters/train"), ("get", "/api/platform/institutions"),
                         ("get", "/api/platform/registration-requests"), ("patch", "/api/admin/institution")):
        r = getattr(client, method)(path, headers=s, **({"json": {}} if method != "get" else {}))
        assert r.status_code == 403, (method, path, r.status_code)


def test_10_college_admin_cannot_reach_other_college(client, world):
    a_admin = world["a"]["admin"]
    b_students = client.get("/api/admin/students", headers=world["b"]["admin"]).json()
    assert client.patch(f"/api/admin/students/{b_students[0]['id']}", json={"is_active": False}, headers=a_admin).status_code == 404
    assert client.get("/api/platform/users", headers=a_admin).status_code == 403
    a_students = client.get("/api/admin/students", headers=a_admin).json()
    assert all(s["email"].endswith("@alpha-college.edu") for s in a_students)


# 11 + 12 ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo(client, root):
    """A demo college with demo accounts, set up with the same command administrators run."""
    req_id = apply_college(client, "Demo Campus", "demo-campus.edu", admin_email="admin@demo-campus.edu", password="Showcase-key-777")
    inst_id = client.post(f"/api/platform/registration-requests/{req_id}/approve", headers=root).json()["institution"]["id"]
    register_student(client, inst_id, "student@demo-campus.edu")
    spec = importlib.util.spec_from_file_location("manage", BASE_DIR / "scripts" / "manage.py")
    manage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manage)
    manage.setup_demo(argparse.Namespace(name="Demo Campus", admin_email="admin@demo-campus.edu",
                                         student_email="student@demo-campus.edu", super_email="demo.super@platform-tests.org"))
    return inst_id


def test_11_quick_demo_access_all_three_roles(client, demo):
    status = client.get("/api/auth/demo-status").json()
    assert status["enabled"] and all(status["roles"].values())
    expected = {"student": "/api/catalog/summary", "college_admin": "/api/admin/dashboard", "super_admin": "/api/platform/status"}
    for role, path in expected.items():
        r = client.post("/api/auth/demo-login", json={"role": role})
        assert r.status_code == 200, r.text
        user = r.json()["user"]
        assert user["role"] == role and user["is_demo"]
        if role != "super_admin":
            assert user["institution"]["id"] == demo
        assert client.get(path, headers=bearer(r.json()["access_token"])).status_code == 200
    assert client.post("/api/auth/demo-login", json={"role": "owner"}).status_code == 422


def test_12_demo_accounts_cannot_touch_real_data(client, demo, world):
    sup = bearer(client.post("/api/auth/demo-login", json={"role": "super_admin"}).json()["access_token"])
    real = world["a"]["id"]
    assert client.post(f"/api/platform/institutions/{real}/suspend", headers=sup).status_code == 404
    assert client.patch(f"/api/platform/institutions/{real}", json={"name": "Hacked"}, headers=sup).status_code == 404
    assert client.get("/api/platform/registration-requests", headers=sup).json()["restricted"] is True
    names = {i["name"] for i in client.get("/api/platform/institutions", headers=sup).json()}
    assert names == {"Demo Campus"}
    users = client.get("/api/platform/users", headers=sup).json()["items"]
    assert users and all(u["is_demo"] for u in users)  # no real student records
    assert client.post("/api/platform/institutions", json={"institution_name": "Fake U", "allowed_email_domains": ["fake-u.edu"],
                                                          "admin_full_name": "Fake", "admin_email": "a@fake-u.edu",
                                                          "admin_password": "Fake-pass-77"}, headers=sup).status_code == 403
    adm = bearer(client.post("/api/auth/demo-login", json={"role": "college_admin"}).json()["access_token"])
    assert client.patch("/api/auth/me", json={"current_password": "x", "new_password": "New-pass-777"}, headers=adm).status_code == 403
    assert client.post("/api/models/adapters/train", json={}, headers=adm).status_code == 403
    # demo admin can change its own demo college, and reset restores it
    assert client.patch("/api/admin/institution", json={"allowed_email_domains": ["demo-campus.edu", "students.demo-campus.edu"]},
                        headers=adm).status_code == 200
    reset = client.post("/api/platform/demo/reset", headers=sup)
    assert reset.status_code == 200
    assert client.get("/api/admin/institution", headers=adm).json()["allowed_email_domains"] == ["demo-campus.edu"]


def test_demo_access_can_be_disabled(client, demo):
    from shared.config import get_settings

    s = get_settings()
    s.demo_access_enabled = False
    try:
        assert client.post("/api/auth/demo-login", json={"role": "student"}).status_code == 404
        assert client.get("/api/auth/demo-status").json()["enabled"] is False
    finally:
        s.demo_access_enabled = True


# 13 + 15 ------------------------------------------------------------------------------


def test_13_and_15_sessions_refresh_logout_and_reuse_detection(client, world):
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": "student@beta-university.edu", "password": "Learner-key-1", "portal": "student"})
    access, first_cookie = r.json()["access_token"], _cookie(client)
    assert first_cookie
    # 15: a page reload has only the cookie; /refresh restores the session with a rotated token
    again = client.post("/api/auth/refresh")
    assert again.status_code == 200 and again.json()["user"]["email"] == "student@beta-university.edu"
    second_cookie = _cookie(client)
    assert second_cookie and second_cookie != first_cookie
    # 13: logout revokes the session: the cookie and the still-unexpired access token both stop working
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me", headers=bearer(access)).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(again.json()["access_token"])).status_code == 401
    client.cookies.set("aa_refresh", second_cookie, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401
    client.cookies.clear()


def test_refresh_token_reuse_revokes_session(client, world, monkeypatch):
    from backend.app.auth import service

    monkeypatch.setattr(service, "ROTATION_GRACE_SECONDS", -1)  # treat every reuse as theft
    register_student(client, world["a"]["id"], "reuse@alpha-college.edu", password="Rotation-key-123")
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"email": "reuse@alpha-college.edu", "password": "Rotation-key-123"})
    stolen = _cookie(client)
    assert client.post("/api/auth/refresh").status_code == 200
    client.cookies.clear()
    client.cookies.set("aa_refresh", stolen, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401
    assert client.get("/api/auth/me", headers=bearer(r.json()["access_token"])).status_code == 401
    client.cookies.clear()


# 14 -----------------------------------------------------------------------------------


def test_14_password_reset_flow(client, world):
    email = "resetme@alpha-college.edu"
    old_session = register_student(client, world["a"]["id"], email, password="Original-key-1")
    r = client.post("/api/auth/forgot-password", json={"email": email})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@alpha-college.edu"})
    assert r.status_code == unknown.status_code == 200 and r.json()["message"] == unknown.json()["message"]  # no account enumeration
    token = outbox_reset_token(email)
    weak = client.post("/api/auth/reset-password", json={"token": token, "password": "short"})
    assert weak.status_code == 422
    ok = client.post("/api/auth/reset-password", json={"token": token, "password": "Brand-new-pass-9"})
    assert ok.status_code == 200
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "Another-pass-9"}).status_code == 400  # single use
    assert client.get("/api/auth/me", headers=old_session).status_code == 401  # every session signed out
    assert client.post("/api/auth/login", json={"email": email, "password": "Original-key-1"}).status_code == 401
    login(client, email, "Brand-new-pass-9")


def test_verification_code_attempt_limit(client, world):
    email = "limited@alpha-college.edu"
    client.post("/api/auth/register/student", json={"institution_id": world["a"]["id"], "full_name": "Limit Test",
                                                    "email": email, "password": "Strong-pass-42"})
    real = outbox_code(email)
    wrong = "123456" if real != "123456" else "654321"
    for _ in range(5):
        assert client.post("/api/auth/verify-email", json={"email": email, "code": wrong, "purpose": "student"}).status_code == 400
    # after too many wrong attempts even the right code is refused until a new one is requested
    assert client.post("/api/auth/verify-email", json={"email": email, "code": real, "purpose": "student"}).status_code == 400
    assert client.post("/api/auth/resend-verification", json={"email": email, "purpose": "student"}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"email": email, "code": outbox_code(email), "purpose": "student"}).status_code == 200


# 16 + security -------------------------------------------------------------------------


def test_16_protected_endpoints_require_authentication(client):
    for path in ("/api/auth/me", "/api/admin/dashboard", "/api/platform/status", "/api/catalog/summary", "/api/chat/sessions"):
        assert client.get(path).status_code == 401, path


def test_login_rate_limited(client, world):
    for _ in range(8):
        assert client.post("/api/auth/login", json={"email": "student@alpha-college.edu", "password": "wrong-guess"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "student@alpha-college.edu", "password": "wrong-guess"})
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_no_public_super_admin_registration_or_role_injection(client, world):
    r = client.post("/api/auth/register/student", json={"institution_id": world["a"]["id"], "full_name": "Sneaky",
                                                        "email": "sneaky@alpha-college.edu", "password": "Strong-pass-42", "role": "super_admin"})
    assert r.status_code == 201  # extra field ignored
    v = client.post("/api/auth/verify-email", json={"email": "sneaky@alpha-college.edu", "code": outbox_code("sneaky@alpha-college.edu"),
                                                    "purpose": "student"})
    assert v.json()["user"]["role"] == "student"
    assert client.post("/api/auth/register/super-admin", json={}).status_code in (404, 405)
