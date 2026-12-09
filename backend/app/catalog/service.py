"""Read access to a published course catalog. Every query is scoped by institution and version."""
from __future__ import annotations

import threading

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.app.database.connection import session_factory
from backend.app.database.models import Course, Prerequisite
from shared.utilities import code_key

_keys_cache: dict[tuple[int, int], set[str]] = {}
_cache_lock = threading.Lock()


class PublishedCatalog:
    """CatalogAccess implementation handed to the RAG and Hybrid pipelines.

    Opens short-lived sessions of its own because retrieval runs in a worker thread.
    A dataset version is immutable once stored, so its set of course keys is cached.
    """

    def __init__(self, institution_id: int, version_id: int) -> None:
        self.institution_id = institution_id
        self.version_id = version_id

    def known_keys(self) -> set[str]:
        cache_key = (self.institution_id, self.version_id)
        with _cache_lock:
            cached = _keys_cache.get(cache_key)
        if cached is not None:
            return cached
        with session_factory()() as db:
            keys = set(db.scalars(select(Course.code_key).where(
                Course.institution_id == self.institution_id, Course.dataset_version_id == self.version_id)))
        with _cache_lock:
            _keys_cache[cache_key] = keys
            while len(_keys_cache) > 32:
                _keys_cache.pop(next(iter(_keys_cache)))
        return keys

    def documents_for(self, keys: list[str]) -> list[dict]:
        if not keys:
            return []
        with session_factory()() as db:
            rows = db.execute(select(Course.course_code, Course.code_key, Course.course_title, Course.document_text, Course.source_record)
                              .where(Course.institution_id == self.institution_id, Course.dataset_version_id == self.version_id,
                                     Course.code_key.in_(keys))).all()
        by_key = {r.code_key: r for r in rows}
        return [{"course_code": r.course_code, "code_key": r.code_key, "title": r.course_title, "text": r.document_text,
                 "source_record": r.source_record} for k in keys if (r := by_key.get(k))]


def invalidate_cache(institution_id: int, version_id: int) -> None:
    with _cache_lock:
        _keys_cache.pop((institution_id, version_id), None)


def list_courses(db: Session, institution_id: int, version_id: int, search: str | None, department: str | None,
                 page: int, page_size: int) -> dict:
    base = select(Course).where(Course.institution_id == institution_id, Course.dataset_version_id == version_id)
    if department:
        base = base.where(Course.department == department)
    if search and search.strip():
        term = search.strip()
        like = f"%{term}%"
        key_like = f"{code_key(term)}%"
        conds = [Course.course_title.like(like), Course.course_code.like(like)]
        if code_key(term):
            conds.append(Course.code_key.like(key_like))
        base = base.where(or_(*conds))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(Course.course_code).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "page": page, "page_size": page_size,
            "items": [{"course_code": c.course_code, "course_title": c.course_title, "credits": c.credits, "department": c.department,
                       "academic_period": c.academic_period,
                       "prerequisite_count": sum(1 for r in c.requisites if r.kind == "prerequisite")} for c in rows]}


def list_departments(db: Session, institution_id: int, version_id: int) -> list[str]:
    rows = db.scalars(select(Course.department).where(Course.institution_id == institution_id, Course.dataset_version_id == version_id,
                                                      Course.department.is_not(None)).distinct().order_by(Course.department))
    return list(rows)


def _requisite_view(items: list[Prerequisite], known: set[str]) -> dict:
    listed = [{"course_code": r.prerequisite_course_code, "relationship_type": r.relationship_type, "group_id": r.group_id,
               "in_catalog": r.prerequisite_code_key in known} for r in items]
    if not items:
        structure = "none"
    elif all(r.relationship_type == "unspecified" for r in items):
        structure = "unspecified"
    else:
        structure = "structured"
    groups: dict[int, list[str]] = {}
    for r in items:
        if r.group_id is not None:
            groups.setdefault(r.group_id, []).append(r.prerequisite_course_code)
    return {"items": listed, "structure": structure, "groups": [{"group_id": g, "courses": c, "type": "one_of" if len(c) > 1 else "required"}
                                                               for g, c in sorted(groups.items())]}


def course_detail(db: Session, institution_id: int, version_id: int, code: str) -> dict | None:
    course = db.scalar(select(Course).where(Course.institution_id == institution_id, Course.dataset_version_id == version_id,
                                            Course.code_key == code_key(code)))
    if course is None:
        return None
    known = PublishedCatalog(institution_id, version_id).known_keys()
    required_by = db.execute(
        select(Course.course_code, Course.course_title).join(Prerequisite, Prerequisite.course_id == Course.id)
        .where(Prerequisite.institution_id == institution_id, Prerequisite.dataset_version_id == version_id,
               Prerequisite.prerequisite_code_key == course.code_key, Prerequisite.kind == "prerequisite")
        .order_by(Course.course_code)).all()
    missing = [label for field, label in (("course_title", "title"), ("description", "description"), ("credits", "credits"),
                                          ("department", "department"), ("academic_period", "academic period"))
               if getattr(course, field) is None]
    return {
        "course_code": course.course_code, "course_title": course.course_title, "description": course.description,
        "credits": course.credits, "department": course.department, "academic_period": course.academic_period,
        "prerequisite_text": course.prerequisite_text, "corequisite_text": course.corequisite_text,
        "prerequisites": _requisite_view([r for r in course.requisites if r.kind == "prerequisite"], known),
        "corequisites": _requisite_view([r for r in course.requisites if r.kind == "corequisite"], known),
        "required_by": [{"course_code": r.course_code, "course_title": r.course_title} for r in required_by],
        "extra": course.extra or {}, "missing_fields": missing, "source_record": course.source_record,
        "dataset_version_id": version_id,
    }


_suggestion_cache: dict[tuple[int, int], list[str]] = {}


def suggested_questions(db: Session, institution_id: int, version_id: int) -> list[str]:
    """Example questions about courses that exist in this college's published catalog.

    Chosen deterministically per dataset version (a version is immutable), so every college gets examples that
    work with its own data instead of fixed course codes from one catalog.
    """
    key = (institution_id, version_id)
    if key in _suggestion_cache:
        return _suggestion_cache[key]
    scope = (Course.institution_id == institution_id, Course.dataset_version_id == version_id)
    total = db.scalar(select(func.count()).select_from(Course).where(*scope)) or 0
    if not total:
        return []

    def pick(*conds, having: int | None = None) -> str | None:
        q = select(Course.course_code).where(*scope, *conds)
        if having is not None:
            q = (q.join(Prerequisite, (Prerequisite.course_id == Course.id) & (Prerequisite.kind == "prerequisite"))
                 .group_by(Course.id, Course.course_code).having(func.count(Prerequisite.id) >= having))
        n = db.scalar(select(func.count()).select_from(q.subquery())) or 0
        if not n:
            return None
        return db.scalar(q.order_by(Course.code_key).offset((version_id * 7919) % n).limit(1))

    out: list[str] = []
    if code := pick(having=1):
        out.append(f"What are the prerequisites for {code}?")
    if code := pick(Course.course_title.is_not(None)):
        out.append(f"Is {code} offered?")
    if code := pick(Course.description.is_not(None)):
        out.append(f"What is {code} about?")
    elif code := pick(Course.credits.is_not(None)):
        out.append(f"How many credits does {code} carry?")
    if code := pick(having=2):
        out.append(f"Are all the listed prerequisites for {code} mandatory?")
    _suggestion_cache[key] = out
    return out
