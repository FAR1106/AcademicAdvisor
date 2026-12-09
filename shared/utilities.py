"""Small shared helpers: course-code handling, hashing, timing."""
from __future__ import annotations

import hashlib
import html
import re
import time
from contextlib import contextmanager
from typing import Iterable

# Typical "DEPT 123" style code: 2-6 letters, optional separator, 2-4 digits, optional suffix.
_CODE_RE = re.compile(r"\b([A-Za-z]{2,6})[\s\-_]?(\d{2,4}[A-Za-z]{0,2})\b")
_STRICT_CODE_RE = re.compile(r"^([A-Za-z]{2,6})[\s\-_]*(\d{2,4}[A-Za-z]{0,2})$")
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[.\-_/][A-Za-z0-9]+)*")

# Words that match the code pattern but are not course codes in ordinary questions.
_CODE_STOPWORDS = {
    "FALL", "SPRING", "SUMMER", "WINTER", "YEAR", "TERM", "LEVEL", "TOP", "IN", "OF", "THE", "OR", "AND", "FOR", "TO",
    "AT", "BY", "ON", "IS", "AS", "AN", "ANY", "ALL", "ONE", "TWO", "WITH", "FROM", "THAN", "LEAST", "OVER", "ABOUT",
    "AFTER", "BEFORE", "SINCE", "UNTIL", "ROOM", "AGE", "NEXT", "LAST", "PAST", "SOME", "HAS", "HAVE", "TAKE", "TOOK",
    "AROUND", "MAX", "MIN", "UNDER", "ABOVE", "BELOW", "ONLY", "JUST", "LIKE", "NEED", "GRADE", "PAGE", "STEP", "WEEK",
}


def code_key(code: str) -> str:
    """Comparison key for a course code: uppercase letters and digits only."""
    return re.sub(r"[^A-Z0-9]", "", str(code).upper())


def normalize_course_code(raw: object) -> str:
    """Canonical display form. 'cs225' -> 'CS 225'; unusual formats are kept, trimmed and uppercased."""
    text = re.sub(r"\s+", " ", str(raw or "")).strip().upper()
    m = _STRICT_CODE_RE.match(text)
    if m:
        return f"{m.group(1).upper()} {m.group(2).upper()}"
    return text


def looks_like_course_code(raw: object) -> bool:
    text = str(raw or "").strip()
    return bool(text) and bool(_STRICT_CODE_RE.match(text))


def find_course_codes(text: str) -> list[str]:
    """Course-code-shaped mentions in free text, normalised, in order, de-duplicated."""
    seen: dict[str, None] = {}
    for m in _CODE_RE.finditer(text or ""):
        if m.group(1).upper() in _CODE_STOPWORDS:
            continue
        seen.setdefault(f"{m.group(1).upper()} {m.group(2).upper()}", None)
    return list(seen)


def candidate_code_keys(text: str) -> list[str]:
    """Keys of single tokens and runs of two or three adjacent tokens, for matching catalogs with unusual code
    formats (three tokens covers prefixes written with a space, such as UW's 'E E 235' or 'B BIO 180')."""
    tokens = [t for t in _TOKEN_RE.findall(text or "")]
    keys: dict[str, None] = {}
    for i in range(len(tokens)):
        for width in (1, 2, 3):
            if i + width > len(tokens):
                break
            k = code_key("".join(tokens[i:i + width]))
            # The last token must carry the number, so 'take CS 225' does not yield 'TAKECS225'.
            if len(k) >= 3 and any(c.isdigit() for c in tokens[i + width - 1]) and (width == 1 or len(tokens[i]) <= 6):
                keys.setdefault(k, None)
    return list(keys)


def sha256_text(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_text(value: object) -> str | None:
    """Trim a cell value; empty / NaN-like values become None."""
    if value is None:
        return None
    try:
        if value != value:  # NaN
            return None
    except Exception:
        pass
    text = str(value)
    if "&" in text and ";" in text:
        text = html.unescape(text)  # some catalogs export HTML-escaped text, e.g. "Algorithms &amp; Models"
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower() in {"", "nan", "none", "null", "n/a", "na", "-", "--"}:
        return None
    return text


def chunked(items: list, size: int) -> Iterable[list]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class StageTimer:
    """Records wall-clock duration of named stages in milliseconds."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.stages: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.add(name, (time.perf_counter() - t0) * 1000)

    def add(self, name: str, ms: float) -> None:
        self.stages[name] = round(self.stages.get(name, 0.0) + ms, 2)

    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 2)
