"""In-memory sliding-window rate limiting for authentication endpoints.

Per process: suitable for the single-process deployment used here. A multi-process
deployment needs a shared store (e.g. Redis) instead.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from shared.config import get_settings

# name -> (max requests, window seconds)
LIMITS: dict[str, tuple[int, int]] = {
    "login_ip": (30, 300),
    "login_account": (8, 300),
    "register_ip": (10, 3600),
    "verify_account": (10, 900),
    "resend_account": (4, 900),
    "forgot_ip": (5, 900),
    "reset_ip": (10, 900),
    "demo_ip": (20, 300),
    "refresh_ip": (120, 300),
}

_hits: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check(name: str, key: str) -> None:
    """Record a hit; raise 429 when the limit for this name+key is exceeded."""
    if not get_settings().rate_limit_enabled:
        return
    limit, window = LIMITS[name]
    now = time.monotonic()
    bucket_key = f"{name}:{key.lower()}"
    with _lock:
        bucket = _hits[bucket_key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = int(window - (now - bucket[0])) + 1
            raise HTTPException(429, f"Too many attempts. Please wait {max(retry // 60, 1)} minute(s) and try again.",
                                headers={"Retry-After": str(retry)})
        bucket.append(now)


def reset() -> None:
    with _lock:
        _hits.clear()
