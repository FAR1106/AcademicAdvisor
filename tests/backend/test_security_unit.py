"""Password hashing, JWT handling and upload checks (no database needed)."""
from __future__ import annotations

import time

import jwt
import pytest

from backend.app.auth.security import create_access_token, decode_access_token, hash_password, verify_password
from backend.app.datasets.service import DatasetError, check_upload
from shared.config import get_settings


def test_password_hashing():
    h = hash_password("correct horse battery staple")
    assert h != "correct horse battery staple" and h.startswith("$2")
    assert verify_password("correct horse battery staple", h)
    assert not verify_password("wrong", h)
    # bcrypt's 72-byte limit does not make long passwords collide
    long_a, long_b = "x" * 80 + "a", "x" * 80 + "b"
    assert not verify_password(long_b, hash_password(long_a))


def test_jwt_roundtrip_and_tampering():
    token = create_access_token(5, "student", 2, "session-1")
    payload = decode_access_token(token)
    assert payload["sub"] == "5" and payload["inst"] == 2
    head, body, sig = token.split(".")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(f"{head}.{body}.{sig[:-2]}AA")
    forged = jwt.encode({"sub": "5", "sid": "s", "typ": "access", "role": "super_admin", "exp": time.time() + 60}, "not-the-secret-" * 4, algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(forged)


def test_expired_token_rejected():
    s = get_settings()
    expired = jwt.encode({"sub": "1", "sid": "s", "typ": "access", "exp": int(time.time()) - 10}, s.jwt_secret, algorithm=s.jwt_algorithm)
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired)


@pytest.mark.parametrize("name,raw,msg", [
    ("evil.exe", b"MZ", "Unsupported"),
    ("catalog.xlsx", b"not a zip", "does not match"),
    ("catalog.pdf", b"hello", "does not match"),
    ("catalog.csv", b"a,b\x00\x00", "binary"),
    ("catalog.csv", b"", "empty"),
])
def test_upload_checks(name, raw, msg):
    with pytest.raises(DatasetError, match=msg):
        check_upload(name, raw)


def test_upload_size_limit():
    with pytest.raises(DatasetError, match="larger than"):
        check_upload("big.csv", b"a" * (get_settings().max_upload_bytes + 1))
