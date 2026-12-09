"""College-admin endpoints for the dataset lifecycle. All scoped to the caller's institution."""
from __future__ import annotations

from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import require_college_admin
from backend.app.database.connection import get_db
from backend.app.database.models import DatasetUpload, DatasetVersion, User
from backend.app.datasets import service
from shared.config import get_settings
from shared.dataset_loader import ALL_TARGETS, CANONICAL_FIELDS, FIELD_LABELS, SUPPORTED_EXTENSIONS

router = APIRouter(prefix="/datasets", tags=["datasets"])


class MappingBody(BaseModel):
    mapping: dict[str, str]


def _upload(db: Session, user: User, upload_id: int) -> DatasetUpload:
    upload = db.scalar(select(DatasetUpload).where(DatasetUpload.id == upload_id, DatasetUpload.institution_id == user.institution_id))
    if upload is None:
        raise HTTPException(404, "Upload not found")
    return upload


def _version(db: Session, user: User, version_id: int) -> DatasetVersion:
    version = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id, DatasetVersion.institution_id == user.institution_id))
    if version is None:
        raise HTTPException(404, "Dataset version not found")
    return version


def _upload_view(upload: DatasetUpload) -> dict:
    return {"id": upload.id, "filename": upload.original_filename, "file_format": upload.file_format, "file_size": upload.file_size,
            "status": upload.status, "row_count": upload.row_count, "inspection": upload.inspection,
            "confirmed_mapping": upload.confirmed_mapping, "validation_report": upload.validation_report,
            "created_at": upload.created_at.isoformat() + "Z"}


@router.get("/schema")
def schema(_: User = Depends(require_college_admin)) -> dict:
    s = get_settings()
    return {"targets": [{"value": t, "label": FIELD_LABELS[t], "single": t in CANONICAL_FIELDS} for t in ALL_TARGETS],
            "supported_extensions": sorted(SUPPORTED_EXTENSIONS), "max_upload_size_mb": s.max_upload_size_mb}


@router.post("/uploads", status_code=201)
async def upload_dataset(file: UploadFile = File(...), user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    limit = get_settings().max_upload_bytes
    raw = await file.read(limit + 1)  # never buffer more than the limit
    try:
        # Parsing and inspecting a large catalog takes seconds; keep it off the event loop.
        upload = await run_in_threadpool(service.create_upload, db, user.institution, user.id, file.filename or "upload", raw)
    except service.DatasetError as exc:
        raise HTTPException(422, str(exc))
    return _upload_view(upload)


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    return _upload_view(_upload(db, user, upload_id))


@router.post("/uploads/{upload_id}/validate")
def validate(upload_id: int, body: MappingBody, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    try:
        return service.validate_upload(db, _upload(db, user, upload_id), body.mapping, user.id)
    except service.DatasetError as exc:
        raise HTTPException(422, str(exc))


@router.post("/uploads/{upload_id}/commit", status_code=201)
def commit(upload_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    try:
        version = service.commit_upload(db, _upload(db, user, upload_id), user.id)
    except service.DatasetError as exc:
        raise HTTPException(422, str(exc))
    return service.version_view(version, user.institution.published_version_id)


@router.get("/versions")
def versions(user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(DatasetVersion).where(DatasetVersion.institution_id == user.institution_id)
                      .order_by(DatasetVersion.version_number.desc())).all()
    return [service.version_view(v, user.institution.published_version_id) for v in rows]


@router.get("/versions/{version_id}")
def version_detail(version_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    version = _version(db, user, version_id)
    view = service.version_view(version, user.institution.published_version_id)
    if version.upload_id:
        upload = db.get(DatasetUpload, version.upload_id)
        if upload is not None and upload.institution_id == user.institution_id:
            view["validation_report"] = upload.validation_report
            view["mapping"] = upload.confirmed_mapping
    return view


@router.post("/versions/{version_id}/publish")
def publish(version_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    try:
        return service.publish_version(db, user.institution, _version(db, user, version_id), user.id)
    except service.DatasetError as exc:
        raise HTTPException(409, str(exc))


@router.post("/versions/{version_id}/reindex", status_code=202)
def reindex(version_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> dict:
    try:
        service.reindex_version(db, user.institution, _version(db, user, version_id), user.id)
    except service.DatasetError as exc:
        raise HTTPException(409, str(exc))
    return {"status": "indexing"}


@router.delete("/versions/{version_id}", status_code=204)
def delete(version_id: int, user: User = Depends(require_college_admin), db: Session = Depends(get_db)) -> None:
    try:
        service.delete_version(db, user.institution, _version(db, user, version_id), user.id)
    except service.DatasetError as exc:
        raise HTTPException(409, str(exc))
