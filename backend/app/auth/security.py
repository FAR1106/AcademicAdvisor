"""Password hashing (bcrypt), JWT access tokens, one-time codes and the password policy."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from shared.config import get_settings


def _prehash(password: str) -> bytes:
    # bcrypt only reads the first 72 bytes; pre-hashing keeps long passphrases fully significant.
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(password), password_hash.encode("ascii"))
    except ValueError:
        return False


def password_problem(password: str, email: str = "", name: str = "") -> str | None:
    """None if acceptable, otherwise a message saying what to change."""
    if len(password) < 8:
        return "Use at least 8 characters."
    if len(password) > 200:
        return "Use at most 200 characters."
    if len(set(password)) < 4:
        return "Use a less repetitive password."
    classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if len(password) < 14 and classes < 3:
        return "Use at least three of: lowercase letters, uppercase letters, numbers, symbols (or 14+ characters)."
    low = password.lower()
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in low:
        return "The password must not contain your email address."
    if any(len(part) >= 4 and part.lower() in low for part in name.split()):
        return "The password must not contain your name."
    if low in {"password1!", "password123", "qwerty123!", "letmein123", "welcome123"}:
        return "This password is too common."
    return None


def _secret() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET is missing or too short. Set a random value of at least 32 characters in .env.")
    return secret


def create_access_token(user_id: int, role: str, institution_id: int | None, session_id: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "role": role, "inst": institution_id, "sid": session_id, "typ": "access",
               "iat": now, "exp": now + timedelta(minutes=settings.access_token_expire_minutes)}
    return jwt.encode(payload, _secret(), algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    """Raises jwt.PyJWTError on an invalid, tampered or expired token."""
    payload = jwt.decode(token, _secret(), algorithms=[get_settings().jwt_algorithm], options={"require": ["exp", "sub", "sid"]})
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("Not an access token")
    return payload


def keyed_hash(value: str) -> str:
    """HMAC of a code or token; only this is stored, never the value itself."""
    return hmac.new(_secret().encode(), value.encode(), hashlib.sha256).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def new_token() -> str:
    return secrets.token_urlsafe(32)
