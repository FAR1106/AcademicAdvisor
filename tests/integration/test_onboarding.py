"""Multi-college onboarding acceptance workflow (steps 1-12 of the specification), end to end through the API."""
from __future__ import annotations

import re

import pytest

from tests.integration.conftest import login, outbox_code, register_student

pytestmark = [pytest.mark.integration]

ORION = {"name": "Orion State University", "domain": "orion-state.edu", "email": "registrar@orion-state.edu", "pw": "Lighthouse-key-41"}
VEGA = {"name": "Vega Polytechnic", "domain": "vega-poly.edu", "email": "dean@vega-poly.edu", "pw": "Copperleaf-key-52"}


def register_college(client, c: dict, **overrides) -> dict:
    body = {"admin_full_name": "Morgan Reyes", "designation": "Registrar", "email": c["email"], "password": c["pw"],
            "institution_name": c["name"], "institution_type": "University", "website": f"www.{c['domain']}", "country": "Testland",
            "address": "100 College Way, Testville", "allowed_email_domains": [c["domain"]],
            "verification_notes": "Directory listing at the official website", **overrides}
    r = client.post("/api/auth/register/college-admin", json=body)
    assert r.status_code == 201, r.text
    v = client.post("/api/auth/verify-email", json={"email": c["email"], "code": outbox_code(c["email"]), "purpose": "college_admin"})
    assert v.status_code == 200, v.text
    assert v.json()["status"] == "pending_review" and "Pending Approval" in v.json()["message"]
    return r.json()


def test_registration_requires_institution_details(client):
    incomplete = client.post("/api/auth/register/college-admin", json={
        "admin_full_name": "A B", "designation": "Dean", "email": "dean@nodetails.edu", "password": "Granite-key-77",
        "institution_name": "No Details College", "allowed_email_domains": ["nodetails.edu"]})
    assert incomplete.status_code == 422
    fields = {e["loc"][-1] for e in incomplete.json()["detail"]}
    assert {"institution_type", "website", "country", "address"} <= fields
    bad_site = client.post("/api/auth/register/college-admin", json={
        "admin_full_name": "A B", "designation": "Dean", "email": "dean@nodetails.edu", "password": "Granite-key-77",
        "institution_name": "No Details College", "institution_type": "College", "website": "not a website", "country": "X",
        "address": "Somewhere 1", "allowed_email_domains": ["nodetails.edu"]})
    assert bad_site.status_code == 422


def test_full_multi_college_workflow(client, root):
    # 1. a new college submits a registration request; the super admin is notified
    req = register_college(client, ORION)
    from backend.app.core.mailer import latest_outbox_message

    note = latest_outbox_message("root.admin@platform-tests.org")
    assert note and ORION["name"] in note and "/platform/colleges?tab=pending" in note

    # 2. the super admin sees the pending application with its institutional information
    pending = client.get("/api/platform/registration-requests?status=pending", headers=root).json()["items"]
    app = next(a for a in pending if a["id"] == req["request_id"])
    assert app["institution_type"] == "University" and app["website"] == f"https://www.{ORION['domain']}"
    assert app["address"].startswith("100 College Way") and app["country"] == "Testland" and app["email_verified"]
    # not active and no account before approval
    assert client.post("/api/auth/login", json={"email": ORION["email"], "password": ORION["pw"], "portal": "college_admin"}).status_code == 403
    assert all(i["name"] != ORION["name"] for i in client.get("/api/institutions/public").json())

    # 3 + 4. approval activates the college
    r = client.post(f"/api/platform/registration-requests/{req['request_id']}/approve", headers=root)
    assert r.status_code == 200
    orion_id = r.json()["institution"]["id"]
    detail = client.get(f"/api/platform/institutions/{orion_id}", headers=root).json()
    assert detail["status"] == "approved" and detail["institution_type"] == "University" and detail["country"] == "Testland"
    assert [a["status"] for a in detail["admins"]] == ["active"] and detail["application"]["id"] == req["request_id"]
    assert any(i["id"] == orion_id for i in client.get("/api/institutions/public").json())

    # 5. its initial College Admin signs in to their own institution
    orion_admin = login(client, ORION["email"], ORION["pw"], "college_admin")
    assert client.get("/api/admin/dashboard", headers=orion_admin).json()["institution"]["id"] == orion_id

    # 6. the College Admin configures permitted student email domains (and requires a student ID)
    r = client.patch("/api/admin/institution", headers=orion_admin,
                     json={"allowed_email_domains": [ORION["domain"], f"students.{ORION['domain']}"], "require_student_id": True})
    assert r.status_code == 200 and r.json()["allowed_email_domains"] == [ORION["domain"], f"students.{ORION['domain']}"]

    # 7. a student registers under that college with the newly permitted domain and a student ID
    student_email = f"lena@students.{ORION['domain']}"
    no_id = client.post("/api/auth/register/student", json={"institution_id": orion_id, "full_name": "Lena Park", "email": student_email,
                                                             "password": "Riverstone-key-9"})
    assert no_id.status_code == 422
    register_student(client, orion_id, student_email, password="Riverstone-key-9", student_number="OSU-2031")

    # 8. the student signs in and reaches the correct college
    student = login(client, student_email, "Riverstone-key-9", "student")
    me = client.get("/api/auth/me", headers=student).json()
    assert me["institution"]["id"] == orion_id and me["student_number"] == "OSU-2031" and not me["is_demo"]
    assert client.get("/api/catalog/summary", headers=student).json()["institution"]["name"] == ORION["name"]

    # 9. a second college registers independently
    req2 = register_college(client, VEGA, admin_full_name="Sam Okafor", designation="Dean of Academics")
    vega_id = client.post(f"/api/platform/registration-requests/{req2['request_id']}/approve", headers=root).json()["institution"]["id"]
    vega_admin = login(client, VEGA["email"], VEGA["pw"], "college_admin")

    # 10. the super admin manages both institutions
    listed = {i["id"]: i for i in client.get("/api/platform/institutions", headers=root).json()}
    assert {orion_id, vega_id} <= set(listed)
    assert listed[orion_id]["student_count"] == 1 and listed[orion_id]["last_activity_at"]
    assert listed[vega_id]["admins"][0]["email"] == VEGA["email"]
    assert client.post(f"/api/platform/institutions/{vega_id}/suspend", headers=root).status_code == 200
    assert client.get("/api/admin/dashboard", headers=vega_admin).status_code == 403  # suspended at once
    assert client.post(f"/api/platform/institutions/{vega_id}/approve", headers=root).status_code == 200
    assert client.patch(f"/api/platform/institutions/{vega_id}", json={"institution_type": "Institute of technology", "address": "5 Forge St"},
                        headers=root).json()["institution_type"] == "Institute of technology"

    # 11. college admins cannot access one another's data
    orion_students = client.get("/api/admin/students", headers=orion_admin).json()
    assert [s["email"] for s in orion_students] == [student_email]
    assert client.get("/api/admin/students", headers=vega_admin).json() == []
    assert client.patch(f"/api/admin/students/{orion_students[0]['id']}", json={"is_active": False}, headers=vega_admin).status_code == 404
    assert client.get(f"/api/platform/institutions/{orion_id}", headers=vega_admin).status_code == 403
    # a college only registers once
    again = client.post("/api/auth/register/college-admin", json={
        "admin_full_name": "Second Person", "designation": "Provost", "email": f"provost@{ORION['domain']}", "password": "Saltmarsh-key-63",
        "institution_name": ORION["name"], "institution_type": "University", "website": ORION["domain"], "country": "Testland",
        "address": "100 College Way", "allowed_email_domains": [ORION["domain"]]})
    assert again.status_code == 409


def test_12_super_admin_adds_college_and_provisions_admin_by_invitation(client, root):
    r = client.post("/api/platform/institutions", headers=root, json={
        "institution_name": "Lyra Community College", "institution_type": "Community college", "website": "lyra-cc.edu",
        "country": "Testland", "address": "9 Harbour Rd", "allowed_email_domains": ["lyra-cc.edu"], "require_student_id": False,
        "admin_full_name": "Priya Nair", "admin_email": "it.lead@lyra-cc.edu", "designation": "IT Lead"})
    assert r.status_code == 201, r.text
    lyra_id = r.json()["id"]
    assert r.json()["status"] == "approved" and r.json()["admin"]["status"] == "invited" and r.json()["invitation_delivery"] == "outbox"
    # the invited admin has no usable password until they accept
    from backend.app.core.mailer import latest_outbox_message

    mail = latest_outbox_message("it.lead@lyra-cc.edu")
    assert "invite=1" in mail and "Lyra Community College" in mail
    token = re.search(r"token=([A-Za-z0-9_\-]+)", mail).group(1)
    # resend replaces the first invitation
    assert client.post(f"/api/platform/admins/{r.json()['admin']['id']}/resend-invitation", headers=root).status_code == 200
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "Bluebell-key-74"}).status_code == 400
    token = re.search(r"token=([A-Za-z0-9_\-]+)", latest_outbox_message("it.lead@lyra-cc.edu")).group(1)
    accepted = client.post("/api/auth/reset-password", json={"token": token, "password": "Bluebell-key-74"})
    assert accepted.status_code == 200 and accepted.json()["status"] == "invitation_accepted" and accepted.json()["portal"] == "college_admin"
    lyra_admin = login(client, "it.lead@lyra-cc.edu", "Bluebell-key-74", "college_admin")
    assert client.get("/api/admin/dashboard", headers=lyra_admin).json()["institution"]["id"] == lyra_id
    assert client.post(f"/api/platform/admins/{r.json()['admin']['id']}/resend-invitation", headers=root).status_code == 409

    # assign a second administrator; must use the college's domain
    wrong = client.post(f"/api/platform/institutions/{lyra_id}/admins", headers=root,
                        json={"full_name": "Outside Person", "email": "someone@gmail.com"})
    assert wrong.status_code == 422
    second = client.post(f"/api/platform/institutions/{lyra_id}/admins", headers=root,
                         json={"full_name": "Tom Ellis", "email": "registrar@lyra-cc.edu", "designation": "Registrar"})
    assert second.status_code == 201 and second.json()["status"] == "invited"
    detail = client.get(f"/api/platform/institutions/{lyra_id}", headers=root).json()
    assert [a["status"] for a in detail["admins"]] == ["active", "invited"]
    # the platform cannot pick a password for the administrator
    assert "admin_password" not in r.json()


def test_college_admin_cannot_assign_admins(client, world):
    r = client.post(f"/api/platform/institutions/{world['a']['id']}/admins", headers=world["a"]["admin"],
                    json={"full_name": "X Y", "email": "x@alpha-college.edu"})
    assert r.status_code == 403
