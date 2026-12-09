"""Dataset upload, validation, versioning, indexing, publication and rollback.

Lifecycle of a dataset version:
    draft -> indexing -> indexed -> published -> archived
                     \\-> failed (can be re-indexed or deleted)

Students only ever see the version referenced by institution.published_version_id.
That pointer is switched in a single transaction, and only to a version whose vector
index has been verified, so a partially processed dataset is never served.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.catalog.service import invalidate_cache
from backend.app.core import audit
from backend.app.database.connection import session_scope
from backend.app.database.models import (AdapterVersion, Course, DatasetUpload, DatasetVersion, Institution,
                                         Prerequisite, utcnow)
from shared import embedding_service
from shared.config import get_settings
from shared.dataset_loader import SUPPORTED_EXTENSIONS, DatasetLoadError, inspect_dataset, load_table, validate_mapping
from shared.embedding_service import IndexDocument
from shared.preprocessing import build_document_text, normalise_dataset, required_by_index
from shared.utilities import sha256_text

log = logging.getLogger(__name__)
_index_lock = threading.Lock()  # one embedding job at a time

_MAGIC = {".xlsx": (b"PK\x03\x04",), ".xls": (b"\xd0\xcf\x11\xe0",), ".pdf": (b"%PDF",)}


class DatasetError(ValueError):
    """A problem the administrator can act on; shown as-is."""


def check_upload(filename: str, raw: bytes) -> str:
    """Validate type, size and content signature. Returns the extension."""
    settings = get_settings()
    name = Path(filename or "").name
    ext = Path(name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DatasetError(f"Unsupported file type '{ext or name}'. Supported types: CSV, XLSX, XLS, JSON, PDF.")
    if not raw:
        raise DatasetError("The file is empty.")
    if len(raw) > settings.max_upload_bytes:
        raise DatasetError(f"The file is larger than the {settings.max_upload_size_mb} MB limit.")
    if ext in _MAGIC:
        if not raw.startswith(_MAGIC[ext]):
            raise DatasetError(f"The file content does not match its '{ext}' extension.")
    elif b"\x00" in raw[:4096]:
        raise DatasetError("The file looks like binary data, not text.")
    return ext


def create_upload(db: Session, institution: Institution, user_id: int, filename: str, raw: bytes) -> DatasetUpload:
    ext = check_upload(filename, raw)
    try:
        _, inspection = inspect_dataset(filename, raw)
    except DatasetLoadError as exc:
        raise DatasetError(str(exc)) from exc
    folder = get_settings().upload_path / f"institution_{institution.id}"
    folder.mkdir(parents=True, exist_ok=True)
    stored = folder / f"{uuid.uuid4().hex}{ext}"  # server-generated name; the client's name is never used as a path
    stored.write_bytes(raw)
    upload = DatasetUpload(
        institution_id=institution.id, uploaded_by=user_id, original_filename=Path(filename).name[:255],
        stored_path=str(stored), file_format=ext.lstrip("."), file_size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        status="inspected", row_count=inspection.row_count, inspection=inspection.to_dict())
    db.add(upload)
    db.flush()
    audit.record(db, "dataset.upload", institution_id=institution.id, user_id=user_id, entity_type="dataset_upload",
                 entity_id=upload.id, details={"filename": upload.original_filename, "rows": inspection.row_count})
    db.commit()
    return upload


def _load_upload_table(upload: DatasetUpload):
    path = Path(upload.stored_path)
    if not path.exists():
        raise DatasetError("The uploaded file is no longer available. Please upload it again.")
    try:
        df, _, _ = load_table(upload.original_filename, path.read_bytes())
    except DatasetLoadError as exc:
        raise DatasetError(str(exc)) from exc
    return df


def validate_upload(db: Session, upload: DatasetUpload, mapping: dict[str, str], user_id: int) -> dict:
    if upload.status == "committed":
        raise DatasetError("This upload has already been turned into a dataset version.")
    df = _load_upload_table(upload)
    problems = validate_mapping(mapping, list(df.columns))
    if problems:
        raise DatasetError("The column mapping is not usable: " + " ".join(problems))
    records, report = normalise_dataset(df, mapping)
    index = required_by_index(records)
    preview = [{"course_code": r.course_code, "course_title": r.course_title, "credits": r.credits, "department": r.department,
                "academic_period": r.academic_period, "description": (r.description or "")[:160] or None,
                "prerequisites": [f"{i.course_code} ({i.relationship_type})" for i in r.items("prerequisite")],
                "corequisites": [i.course_code for i in r.items("corequisite")],
                "document": build_document_text(r, index.get(r.code_key, []))} for r in records[:12]]
    upload.confirmed_mapping = mapping
    upload.validation_report = report.model_dump()
    upload.status = "validated" if report.status != "invalid" else "rejected"
    audit.record(db, "dataset.validate", institution_id=upload.institution_id, user_id=user_id, entity_type="dataset_upload",
                 entity_id=upload.id, details={"status": report.status, "valid_records": report.valid_records})
    db.commit()
    return {"report": upload.validation_report, "preview": preview, "can_commit": report.status != "invalid"}


def commit_upload(db: Session, upload: DatasetUpload, user_id: int, background: bool = True) -> DatasetVersion:
    """Create a new dataset version from a validated upload, store its records and start indexing."""
    if upload.status != "validated" or not upload.confirmed_mapping:
        raise DatasetError("Validate the dataset with a confirmed column mapping before creating a version.")
    df = _load_upload_table(upload)
    records, report = normalise_dataset(df, upload.confirmed_mapping)
    if report.status == "invalid" or not records:
        raise DatasetError("The dataset has no valid course records.")
    next_number = (db.scalar(select(func.max(DatasetVersion.version_number)).where(
        DatasetVersion.institution_id == upload.institution_id)) or 0) + 1
    version = DatasetVersion(
        institution_id=upload.institution_id, upload_id=upload.id, version_number=next_number,
        source_filename=upload.original_filename, validation_status=report.status, publication_status="draft",
        course_count=len(records), created_by=user_id, index_status={"stage": "storing"})
    db.add(version)
    db.flush()

    index = required_by_index(records)
    courses = []
    for rec in records:
        text = build_document_text(rec, index.get(rec.code_key, []))
        course = Course(
            institution_id=upload.institution_id, dataset_version_id=version.id, course_code=rec.course_code,
            code_key=rec.code_key, course_title=rec.course_title, description=rec.description, credits=rec.credits,
            department=rec.department, academic_period=rec.academic_period, prerequisite_text=rec.prerequisite_text,
            corequisite_text=rec.corequisite_text, requisites_ambiguous=rec.requisites_ambiguous, extra=rec.extra,
            source_record=rec.source_record, document_text=text, document_hash=sha256_text(text))
        courses.append((course, rec))
    for i in range(0, len(courses), 1000):
        db.add_all([c for c, _ in courses[i:i + 1000]])
        db.flush()
    db.bulk_insert_mappings(Prerequisite, [
        {"institution_id": upload.institution_id, "dataset_version_id": version.id, "course_id": course.id, "kind": item.kind,
         "prerequisite_course_code": item.course_code, "prerequisite_code_key": item.code_key,
         "relationship_type": item.relationship_type, "group_id": item.group_id, "source_text": item.source_text}
        for course, rec in courses for item in rec.requisites])
    upload.status = "committed"
    version.publication_status = "indexing"
    version.index_status = {"stage": "queued", "total": len(records), "embedded": 0, "reused": 0}
    audit.record(db, "dataset.version_created", institution_id=upload.institution_id, user_id=user_id,
                 entity_type="dataset_version", entity_id=version.id,
                 details={"version_number": next_number, "courses": len(records), "filename": upload.original_filename})
    db.commit()
    start_indexing(version.id, background=background)
    return version


def start_indexing(version_id: int, background: bool = True) -> None:
    if background:
        threading.Thread(target=run_index_job, args=(version_id,), name=f"index-v{version_id}", daemon=True).start()
    else:
        run_index_job(version_id)


def resume_interrupted_indexing() -> list[int]:
    """Restart indexing for versions a previous server process left in 'indexing' (stopped, crashed or reloaded).

    Index jobs run in a thread of the server process, so they end with it; without this a version would show
    'Indexing' forever and could never be published. Re-indexing is safe: it clears the version's vectors first.
    """
    with session_scope() as db:
        ids = list(db.scalars(select(DatasetVersion.id).where(DatasetVersion.publication_status == "indexing")
                              .order_by(DatasetVersion.id)))
        for vid in ids:
            v = db.get(DatasetVersion, vid)
            v.index_status = {**(v.index_status or {}), "stage": "queued", "resumed": True}
    for vid in ids:
        log.warning("Resuming interrupted indexing of dataset version %s", vid)
        start_indexing(vid, background=True)
    return ids


def run_index_job(version_id: int) -> None:
    """Generate documents, embed (or reuse) vectors, store and verify them. Never publishes."""
    with _index_lock:
        try:
            with session_scope() as db:
                version = db.get(DatasetVersion, version_id)
                if version is None:
                    return
                institution_id = version.institution_id
                version.publication_status = "indexing"
                version.index_status = {**(version.index_status or {}), "stage": "embedding", "error": None}
                rows = db.execute(select(Course.code_key, Course.course_code, Course.course_title, Course.document_text,
                                         Course.document_hash, Course.source_record)
                                  .where(Course.dataset_version_id == version_id)).all()
            documents = [IndexDocument(
                doc_id=f"v{version_id}:{r.code_key}", text=r.document_text, doc_hash=r.document_hash,
                metadata={"course_code": r.course_code, "code_key": r.code_key, "course_title": r.course_title or "",
                          "source_record": r.source_record}) for r in rows]

            last = {"n": -1}

            def progress(done: int, total: int, reused: int) -> None:
                if done - last["n"] < 256 and done != total:
                    return
                last["n"] = done
                with session_scope() as pdb:
                    v = pdb.get(DatasetVersion, version_id)
                    v.index_status = {"stage": "embedding", "total": len(documents), "embedded": done,
                                      "to_embed": total, "reused": len(documents) - total}

            report = embedding_service.index_version(institution_id, version_id, documents, progress)
            with session_scope() as db:
                version = db.get(DatasetVersion, version_id)
                version.publication_status = "indexed"
                version.embedding_model = report.embedding_model
                version.index_status = {"stage": "verified", "total": report.total, "embedded": report.embedded,
                                        "reused": report.reused, "seconds": report.seconds, **report.detail}
                audit.record(db, "dataset.indexed", institution_id=institution_id, entity_type="dataset_version",
                             entity_id=version_id, details={"embedded": report.embedded, "reused": report.reused, "seconds": report.seconds})
        except Exception as exc:
            log.exception("Indexing failed for dataset version %s", version_id)
            with session_scope() as db:
                version = db.get(DatasetVersion, version_id)
                if version is not None:
                    version.publication_status = "failed"
                    version.index_status = {**(version.index_status or {}), "stage": "failed", "error": str(exc)[:500]}
                    audit.record(db, "dataset.index_failed", institution_id=version.institution_id,
                                 entity_type="dataset_version", entity_id=version_id, details={"error": str(exc)[:300]})


def publish_version(db: Session, institution: Institution, version: DatasetVersion, user_id: int) -> dict:
    """Make a verified version the live catalog. Used for both first publication and rollback."""
    if version.institution_id != institution.id:
        raise DatasetError("Dataset version not found.")
    if institution.published_version_id == version.id:
        raise DatasetError("This version is already published.")
    if version.publication_status not in ("indexed", "archived"):
        raise DatasetError(f"Only a fully indexed version can be published (current state: {version.publication_status}).")
    stored = embedding_service.version_vector_count(institution.id, version.id)
    if stored != version.course_count:
        raise DatasetError(f"The retrieval index is incomplete ({stored} of {version.course_count} records). Re-index this version first.")

    previous_id = institution.published_version_id
    is_rollback = version.publication_status == "archived"
    if previous_id:
        previous = db.get(DatasetVersion, previous_id)
        if previous is not None:
            previous.publication_status = "archived"
    version.publication_status = "published"
    version.published_at = utcnow()
    institution.published_version_id = version.id
    audit.record(db, "dataset.rollback" if is_rollback else "dataset.publish", institution_id=institution.id, user_id=user_id,
                 entity_type="dataset_version", entity_id=version.id,
                 details={"version_number": version.version_number, "previous_version_id": previous_id})
    db.commit()  # single transaction: students switch from the old version to the new one atomically
    invalidate_cache(institution.id, version.id)
    stale = db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == institution.id, AdapterVersion.is_active.is_(True),
                                                    AdapterVersion.trained_dataset_version_id != version.id)).all()
    return {"published_version_id": version.id, "previous_version_id": previous_id, "rollback": is_rollback,
            "adapter_outdated": bool(stale)}


def reindex_version(db: Session, institution: Institution, version: DatasetVersion, user_id: int, background: bool = True) -> None:
    if version.institution_id != institution.id:
        raise DatasetError("Dataset version not found.")
    if version.publication_status == "indexing":
        raise DatasetError("This version is already being indexed.")
    if institution.published_version_id == version.id:
        raise DatasetError("The published version cannot be re-indexed while it is live. Publish another version first.")
    version.publication_status = "indexing"
    version.index_status = {"stage": "queued", "total": version.course_count, "embedded": 0}
    audit.record(db, "dataset.reindex", institution_id=institution.id, user_id=user_id, entity_type="dataset_version", entity_id=version.id)
    db.commit()
    start_indexing(version.id, background=background)


def delete_version(db: Session, institution: Institution, version: DatasetVersion, user_id: int) -> None:
    if version.institution_id != institution.id:
        raise DatasetError("Dataset version not found.")
    if institution.published_version_id == version.id:
        raise DatasetError("The published version cannot be deleted.")
    if version.publication_status == "indexing":
        raise DatasetError("Wait for indexing to finish before deleting this version.")
    embedding_service.delete_version(institution.id, version.id)
    audit.record(db, "dataset.version_deleted", institution_id=institution.id, user_id=user_id, entity_type="dataset_version",
                 entity_id=version.id, details={"version_number": version.version_number})
    db.delete(version)
    db.commit()
    invalidate_cache(institution.id, version.id)


def version_view(version: DatasetVersion, published_id: int | None) -> dict:
    return {"id": version.id, "version_number": version.version_number, "source_filename": version.source_filename,
            "upload_timestamp": version.upload_timestamp.isoformat() + "Z", "validation_status": version.validation_status,
            "publication_status": version.publication_status, "course_count": version.course_count,
            "embedding_model": version.embedding_model, "index_status": version.index_status or {},
            "published_at": version.published_at.isoformat() + "Z" if version.published_at else None,
            "is_published": version.id == published_id}
