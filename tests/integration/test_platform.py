"""End-to-end API tests against a throwaway MySQL database (DB_TEST_NAME).

Covers roles, tenant isolation, invalid tokens, the dataset lifecycle (upload -> map ->
validate -> version -> index -> publish -> rollback), catalog queries and streaming chat.
Indexing and chat need Ollama; those tests are skipped when it is not running.
"""
from __future__ import annotations

import json
import time

import pytest

from tests.integration.conftest import ollama_available, register_student

pytestmark = [pytest.mark.integration]
needs_ollama = pytest.mark.skipif(not ollama_available(), reason="Ollama not running")


def test_health(client):
    body = client.get("/health").json()
    assert body["database"] is True


def test_invalid_tokens_rejected(client, world):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    good = world["a"]["student"]["Authorization"]
    assert client.get("/api/auth/me", headers={"Authorization": good[:-3] + "abc"}).status_code == 401


def test_registration_rules(client, world):
    wrong_domain = client.post("/api/auth/register/student", json={"institution_id": world["a"]["id"], "full_name": "X Y",
                                                                    "email": "someone@beta-university.edu", "password": "Password-123"})
    assert wrong_domain.status_code == 422
    # Self-registration only ever creates students, whatever the email looks like.
    headers = register_student(client, world["a"]["id"], "admin2@alpha-college.edu")
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "student"


def test_role_permissions(client, world):
    student, admin = world["a"]["student"], world["a"]["admin"]
    for path in ("/api/admin/dashboard", "/api/datasets/versions", "/api/evaluation/runs", "/api/admin/students"):
        assert client.get(path, headers=student).status_code == 403, path
    assert client.get("/api/platform/institutions", headers=admin).status_code == 403
    assert client.get("/api/catalog/summary", headers=world["root"]).status_code == 403  # platform admin has no tenant
    assert client.get("/api/admin/dashboard", headers=admin).status_code == 200


def test_tenant_isolation_of_students(client, world):
    a_students = client.get("/api/admin/students", headers=world["a"]["admin"]).json()
    b_students = client.get("/api/admin/students", headers=world["b"]["admin"]).json()
    assert all(s["email"].endswith("@alpha-college.edu") for s in a_students)
    assert all(s["email"].endswith("@beta-university.edu") for s in b_students)
    b_id = b_students[0]["id"]
    assert client.patch(f"/api/admin/students/{b_id}", json={"is_active": False}, headers=world["a"]["admin"]).status_code == 404


def test_suspension_blocks_access(client, world):
    root, b = world["root"], world["b"]
    assert client.post(f"/api/platform/institutions/{b['id']}/suspend", headers=root).status_code == 200
    assert client.get("/api/auth/me", headers=b["student"]).status_code == 403
    assert client.post(f"/api/platform/institutions/{b['id']}/approve", headers=root).status_code == 200
    assert client.get("/api/auth/me", headers=b["student"]).status_code == 200


def _upload(client, headers, filename, content: bytes) -> dict:
    r = client.post("/api/datasets/uploads", headers=headers, files={"file": (filename, content, "application/octet-stream")})
    assert r.status_code == 201, r.text
    return r.json()


def test_upload_rejections(client, world):
    h = world["a"]["admin"]
    r = client.post("/api/datasets/uploads", headers=h, files={"file": ("x.exe", b"MZ\x00", "application/octet-stream")})
    assert r.status_code == 422
    r = client.post("/api/datasets/uploads", headers=h, files={"file": ("x.xlsx", b"not excel", "application/octet-stream")})
    assert r.status_code == 422


def _publish_dataset(client, headers, filename, csv: str) -> int:
    up = _upload(client, headers, filename, csv.encode())
    mapping = {s["column"]: s["target"] for s in up["inspection"]["suggestions"]}
    v = client.post(f"/api/datasets/uploads/{up['id']}/validate", headers=headers, json={"mapping": mapping})
    assert v.status_code == 200 and v.json()["can_commit"], v.text
    c = client.post(f"/api/datasets/uploads/{up['id']}/commit", headers=headers)
    assert c.status_code == 201, c.text
    vid = c.json()["id"]
    for _ in range(120):
        st = next(x for x in client.get("/api/datasets/versions", headers=headers).json() if x["id"] == vid)
        if st["publication_status"] != "indexing":
            break
        time.sleep(1)
    assert st["publication_status"] == "indexed", st
    p = client.post(f"/api/datasets/versions/{vid}/publish", headers=headers)
    assert p.status_code == 200, p.text
    return vid


ALPHA_V1 = "Course,Title,Description,Prerequisites,Credits\nCS 101,Intro to Computing,Basics of programming.,,3\n" \
           "CS 201,Data Structures,Lists and trees.,CS 101,4\nCS 301,Algorithms,Design of algorithms.,CS 201 and (MATH 210 or CS 101),4\n"
ALPHA_V2 = ALPHA_V1 + "CS 401,Machine Learning,Learning from data.,CS 301,4\n"
BETA_V1 = "ModuleCode,ModuleName,Units\nBIO100,Cells,3\nBIO200,Genetics,3\n"


@needs_ollama
def test_dataset_lifecycle_isolation_and_rollback(client, world):
    a, b = world["a"]["admin"], world["b"]["admin"]
    v1 = _publish_dataset(client, a, "alpha_v1.csv", ALPHA_V1)
    _publish_dataset(client, b, "beta_v1.csv", BETA_V1)

    stu_a, stu_b = world["a"]["student"], world["b"]["student"]
    assert client.get("/api/catalog/courses", headers=stu_a).json()["total"] == 3
    detail = client.get("/api/catalog/courses/cs301", headers=stu_a).json()
    assert detail["prerequisites"]["structure"] == "structured"
    assert {g["type"] for g in detail["prerequisites"]["groups"]} == {"required", "one_of"}
    assert client.get("/api/catalog/courses/BIO100", headers=stu_a).status_code == 404  # other college's course
    assert client.get("/api/catalog/courses/CS101", headers=stu_b).status_code == 404

    # other tenant cannot act on this tenant's version
    assert client.post(f"/api/datasets/versions/{v1}/publish", headers=b).status_code == 404

    v2 = _publish_dataset(client, a, "alpha_v2.csv", ALPHA_V2)
    assert client.get("/api/catalog/courses", headers=stu_a).json()["total"] == 4
    versions = {v["id"]: v for v in client.get("/api/datasets/versions", headers=a).json()}
    assert versions[v1]["publication_status"] == "archived" and versions[v2]["is_published"]
    # Unchanged documents reuse their embeddings. CS 101 and CS 201 are unchanged; CS 301's document changes
    # because it now lists CS 401 as a course that requires it, and CS 401 is new.
    assert versions[v2]["index_status"]["reused"] == 2
    assert versions[v2]["index_status"]["embedded"] == 2

    r = client.post(f"/api/datasets/versions/{v1}/publish", headers=a)
    assert r.status_code == 200 and r.json()["rollback"] is True
    assert client.get("/api/catalog/courses", headers=stu_a).json()["total"] == 3
    assert client.delete(f"/api/datasets/versions/{v1}", headers=a).status_code == 409  # live version cannot be deleted


def _stream(client, headers, question, architecture, session_id=None) -> list[dict]:
    with client.stream("POST", "/api/chat/stream", headers=headers,
                       json={"question": question, "architecture": architecture, "session_id": session_id}) as r:
        assert r.status_code == 200
        return [json.loads(line) for line in r.iter_lines() if line.strip()]


@needs_ollama
@pytest.mark.slow
def test_chat_rag_grounded_and_isolated(client, world):
    events = _stream(client, world["a"]["student"], "What are the prerequisites for CS 301?", "rag")
    final = events[-1]
    assert final["type"] == "done", final
    assert "<think>" not in final["answer"] and final["answer"].strip()
    codes = {s["course_code"] for s in final["sources"]}
    assert "CS 301" in codes and not any(c.startswith("BIO") for c in codes)
    assert final["timings"]["ttft_ms"] is not None and final["timings"]["total_ms"] > 0
    sid = events[0]["session_id"]
    # another college's student cannot read the conversation
    assert client.get(f"/api/chat/sessions/{sid}", headers=world["b"]["student"]).status_code == 404
    hist = client.get(f"/api/chat/sessions/{sid}", headers=world["a"]["student"]).json()
    assert [m["role"] for m in hist["messages"]] == ["user", "assistant"]


@needs_ollama
def test_unavailable_architecture_reports_error_not_answer(client, world):
    final = _stream(client, world["a"]["student"], "What is CS 101?", "lora")[-1]
    assert final["type"] == "error" and "adapter" in final["message"].lower()
