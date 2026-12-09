"""Retrieval for RAG and Hybrid: exact course-code lookup plus semantic search.

Explicit course codes are resolved deterministically against the published catalog.
Semantic search over ChromaDB fills the remaining slots. A code that looks like a
course code but has no record is reported as "not in the catalog"; a failed search is
reported as a failure, never as proof that a course does not exist.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from models.common import AdvisorRequest, CatalogAccess
from shared import embedding_service
from shared.config import get_settings
from shared.utilities import StageTimer, candidate_code_keys, code_key, find_course_codes

MAX_EXACT = 4
MAX_RECORD_CHARS = 1400


@dataclass
class RetrievalResult:
    records: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    retrieval_error: str | None = None
    exact_codes: list[str] = field(default_factory=list)

    @property
    def context_keys(self) -> set[str]:
        return {code_key(s["course_code"]) for s in self.sources}


def _clip(text: str) -> str:
    return text if len(text) <= MAX_RECORD_CHARS else text[:MAX_RECORD_CHARS].rsplit(" ", 1)[0] + " ..."


def retrieve(req: AdvisorRequest, catalog: CatalogAccess, timer: StageTimer) -> RetrievalResult:
    assert req.dataset_version_id is not None
    k = req.top_k or get_settings().retrieval_top_k
    result = RetrievalResult()

    with timer.stage("preprocessing_ms"):
        question = " ".join(req.question.split())
        previous_user = [m["content"] for m in req.history if m.get("role") == "user"][-1:]
        shaped = find_course_codes(question)
        candidates = candidate_code_keys(question)
    with timer.stage("database_ms"):
        known = catalog.known_keys()
    with timer.stage("preprocessing_ms"):
        exact_keys = [key for key in dict.fromkeys([code_key(c) for c in shaped] + candidates) if key in known]
        # A code the generic pattern cannot see ('E E 235', 'CS&SS 221') can still name a course in this catalog;
        # it does not count as missing, and the question is about that course, not a follow-up.
        result.not_found = [c for c in shaped if code_key(c) not in known
                            and not any(k != code_key(c) and k.endswith(code_key(c)) for k in exact_keys)]
        names_course = bool(shaped or exact_keys)
        if not names_course and previous_user:
            # Follow-up such as "and what about its prerequisites?": reuse the course from the previous question.
            exact_keys = [key for key in dict.fromkeys(candidate_code_keys(previous_user[0])) if key in known]
        exact_keys = exact_keys[:MAX_EXACT]
        search_text = question if (names_course or not previous_user) else f"{previous_user[0]} {question}"

    seen: set[str] = set()
    if exact_keys:
        with timer.stage("database_ms"):
            docs = catalog.documents_for(exact_keys)
        for doc in docs:
            seen.add(doc["code_key"])
            result.exact_codes.append(doc["course_code"])
            result.records.append(_clip(doc["text"]))
            result.sources.append({"course_code": doc["course_code"], "title": doc.get("title"), "match": "exact",
                                   "similarity": None, "source_record": doc.get("source_record")})

    try:
        with timer.stage("embedding_ms"):
            vector, cached = embedding_service.embed_query(search_text)
        timer.stages["embedding_cached"] = cached
        with timer.stage("retrieval_ms"):
            hits = embedding_service.search(req.institution_id, req.dataset_version_id, vector, k + len(seen))
        added = 0
        for hit in hits:
            meta = hit["metadata"] or {}
            key = meta.get("code_key")
            if key in seen or added >= k:
                continue
            seen.add(key)
            added += 1
            result.records.append(_clip(hit["text"]))
            result.sources.append({"course_code": meta.get("course_code"), "title": meta.get("course_title") or None,
                                   "match": "semantic", "similarity": hit["similarity"], "source_record": meta.get("source_record")})
    except Exception as exc:  # embedding service or vector store unavailable
        result.retrieval_error = str(exc)[:300]
    return result
