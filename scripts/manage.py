"""Administrative commands.

    python scripts/manage.py init-db                 # create the database, apply migrations, seed roles and the super admin
    python scripts/manage.py seed-demo               # demo institution with two dataset versions (UIUC public data)
    python scripts/manage.py setup-demo              # mark it as the demo college + demo accounts for Quick Demo Access
    python scripts/manage.py seed-college --name "University of Washington" --domain uw.edu         --admin-email catalog.admin@uw.edu --files data/raw/uw-courses.csv   # another college (e.g. a second dataset to experiment on)
    python scripts/manage.py register-adapter --manifest models/lora/adapters/<name>/training_manifest.json --institution-id 1
    python scripts/manage.py check                   # connectivity check: MySQL, Ollama, models, ChromaDB
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, select  # noqa: E402

from shared.config import BASE_DIR, get_settings  # noqa: E402


def init_db() -> None:
    from alembic import command
    from alembic.config import Config

    from backend.app.database.connection import check_database, ensure_database_exists, session_scope
    from backend.app.database.init_db import ensure_super_admin, seed_roles

    settings = get_settings()
    if not settings.db_password:
        print("warning: DB_PASSWORD is empty in .env")
    ensure_database_exists()
    command.upgrade(Config(str(BASE_DIR / "alembic.ini")), "head")
    ok, info = check_database()
    print(f"Database '{settings.active_db_name}': {info if ok else 'NOT REACHABLE - ' + info}")
    with session_scope() as db:
        seed_roles(db)
        admin = ensure_super_admin(db)
    print(f"Super admin: {admin.email}" if admin else "Super admin not created (set SUPERADMIN_EMAIL and SUPERADMIN_PASSWORD in .env)")


def _wait_indexed(version_id: int, timeout: int = 3600) -> str:
    from backend.app.database.connection import session_scope
    from backend.app.database.models import DatasetVersion

    started = time.time()
    while time.time() - started < timeout:
        with session_scope() as db:
            v = db.get(DatasetVersion, version_id)
            status, info = v.publication_status, dict(v.index_status or {})
        if status != "indexing":
            print(f"  version {version_id}: {status} {info}")
            return status
        time.sleep(3)
    return "timeout"


def seed_demo(args: argparse.Namespace) -> None:
    """Creates the demo institution through the same service code the API uses."""
    from backend.app.auth.security import hash_password
    from backend.app.database.connection import session_scope
    from backend.app.database.models import (ROLE_STUDENT, DatasetUpload, DatasetVersion, Institution, Role, StudentProfile, User,
                                             utcnow)
    from backend.app.datasets import service as datasets
    from backend.app.institutions.service import create_college

    if not args.admin_password or not args.student_password:
        raise SystemExit("Set DEMO_ADMIN_PASSWORD and DEMO_STUDENT_PASSWORD in .env (or pass --admin-password / --student-password).")
    with session_scope() as db:
        inst = db.scalar(select(Institution).where(Institution.name == args.name))
        if inst is None:
            inst, admin = create_college(db, name=args.name, domains=[args.domain], admin_name="Catalog Administrator",
                                         admin_email=args.admin_email, password_hash=hash_password(args.admin_password),
                                         designation="Catalog administrator (demo)", is_demo=True)
            role = db.scalar(select(Role).where(Role.name == ROLE_STUDENT))
            student = User(institution_id=inst.id, role_id=role.id, email=args.student_email, full_name="Demo Student",
                           password_hash=hash_password(args.student_password), email_verified_at=utcnow(), is_demo=True)
            db.add(student)
            db.flush()
            db.add(StudentProfile(user_id=student.id, institution_id=inst.id))
            print(f"Created institution '{inst.name}' (id {inst.id}), admin {args.admin_email}, student {args.student_email}")
        else:
            admin = db.scalar(select(User).where(User.email == args.admin_email))
            print(f"Institution '{inst.name}' already exists (id {inst.id})")
        inst_id, admin_id = inst.id, admin.id

    for filename in args.files:
        path = BASE_DIR / filename
        with session_scope() as db:
            inst = db.get(Institution, inst_id)
            if db.scalar(select(DatasetVersion.id).where(DatasetVersion.institution_id == inst_id, DatasetVersion.source_filename == path.name)):
                print(f"Dataset {path.name} already loaded; skipping")
                continue
            upload = datasets.create_upload(db, inst, admin_id, path.name, path.read_bytes())
            mapping = {s["column"]: s["target"] for s in upload.inspection["suggestions"]}
            review = [s["column"] for s in upload.inspection["suggestions"] if s["needs_review"]]
            print(f"Uploaded {path.name}: {upload.row_count} rows; mapping accepted for the demo (columns flagged for review: {review})")
            result = datasets.validate_upload(db, upload, mapping, admin_id)
            print(f"  validation: {result['report']['status']}, {result['report']['valid_records']} records")
            upload = db.get(DatasetUpload, upload.id)
            version = datasets.commit_upload(db, upload, admin_id, background=False)
            version_id = version.id
        if _wait_indexed(version_id) != "indexed":
            raise SystemExit("Indexing failed; not publishing")
        with session_scope() as db:
            inst = db.get(Institution, inst_id)
            out = datasets.publish_version(db, inst, db.get(DatasetVersion, version_id), admin_id)
            print(f"  published: {out}")


def _load_and_publish(inst_id: int, admin_id: int, files: list[str], overrides: dict[str, str] | None = None) -> None:
    """Upload, validate, index and publish each file as a new dataset version, as the Datasets page does."""
    from backend.app.database.connection import session_scope
    from backend.app.database.models import DatasetUpload, DatasetVersion, Institution
    from backend.app.datasets import service as datasets

    for filename in files:
        path = Path(filename) if Path(filename).is_absolute() else BASE_DIR / filename
        with session_scope() as db:
            inst = db.get(Institution, inst_id)
            if db.scalar(select(DatasetVersion.id).where(DatasetVersion.institution_id == inst_id, DatasetVersion.source_filename == path.name)):
                print(f"Dataset {path.name} already loaded; skipping")
                continue
            upload = datasets.create_upload(db, inst, admin_id, path.name, path.read_bytes())
            mapping = {s["column"]: s["target"] for s in upload.inspection["suggestions"]}
            unknown = set(overrides or {}) - set(mapping)
            if unknown:
                raise SystemExit(f"--map names columns not in {path.name}: {', '.join(sorted(unknown))}. Columns: {', '.join(mapping)}")
            mapping.update(overrides or {})
            review = [s["column"] for s in upload.inspection["suggestions"] if s["needs_review"] and s["column"] not in (overrides or {})]
            print(f"Uploaded {path.name}: {upload.row_count} rows")
            print("  mapping: " + ", ".join(f"{c} -> {t}" for c, t in mapping.items()))
            if review:
                print(f"  (suggestions accepted without review for: {', '.join(review)}; override with --map COLUMN=FIELD)")
            result = datasets.validate_upload(db, upload, mapping, admin_id)
            report = result["report"]
            print(f"  validation: {report['status']}, {report['valid_records']} records, {report['rejected_rows']} rejected")
            for w in report.get("warnings", []):
                print(f"    - {w['message']}")
            upload = db.get(DatasetUpload, upload.id)
            version = datasets.commit_upload(db, upload, admin_id, background=False)
            version_id = version.id
        if _wait_indexed(version_id) != "indexed":
            raise SystemExit("Indexing failed; not publishing")
        with session_scope() as db:
            inst = db.get(Institution, inst_id)
            out = datasets.publish_version(db, inst, db.get(DatasetVersion, version_id), admin_id)
            print(f"  published: {out}")


def seed_college(args: argparse.Namespace) -> None:
    """Create an approved (non-demo) college with its administrator and publish its dataset(s).

    Each college has its own dataset versions, vector index, model settings, adapters and evaluation runs, so a
    second catalog (for example UW alongside UIUC) is experimented on as a separate college, never by replacing
    another college's published dataset.
    """
    from backend.app.auth.security import hash_password
    from backend.app.database.connection import session_scope
    from backend.app.database.models import Institution, User
    from backend.app.institutions.service import clean_domains, create_college

    if not args.admin_password:
        raise SystemExit("Pass --admin-password (or set COLLEGE_ADMIN_PASSWORD in .env).")
    overrides = {}
    for item in args.map or []:
        col, _, target = item.partition("=")
        if not target:
            raise SystemExit(f"--map expects COLUMN=FIELD, got '{item}'")
        overrides[col.strip()] = target.strip()
    with session_scope() as db:
        inst = db.scalar(select(Institution).where(Institution.name == args.name))
        if inst is None:
            inst, admin = create_college(db, name=args.name, domains=clean_domains(args.domain), admin_name=args.admin_name,
                                         admin_email=args.admin_email.lower(), password_hash=hash_password(args.admin_password),
                                         designation="Catalog administrator", website=args.website, country=args.country)
            from backend.app.database.models import utcnow
            admin.email_verified_at = admin.email_verified_at or utcnow()
            print(f"Created college '{inst.name}' (id {inst.id}), domains {inst.allowed_email_domains}, admin {admin.email}")
        else:
            admin = db.scalar(select(User).where(User.email == args.admin_email.lower(), User.institution_id == inst.id))
            if admin is None:
                raise SystemExit(f"'{inst.name}' exists but {args.admin_email} is not one of its administrators.")
            print(f"College '{inst.name}' already exists (id {inst.id})")
        inst_id, admin_id = inst.id, admin.id
    _load_and_publish(inst_id, admin_id, args.files or [], overrides)
    print(f"Done. Benchmark it with: python -m evaluation.benchmark --institution-id {inst_id}")


def setup_demo(args: argparse.Namespace) -> None:
    """Mark a college as the demo college, flag its demo accounts, create the demo super admin and record a baseline.

    Demo accounts are reached through Quick Demo Access only (POST /api/auth/demo-login); they can change
    nothing outside demo colleges, and 'Reset demo data' returns the demo college to this baseline.
    """
    import secrets

    from backend.app.auth.security import hash_password
    from backend.app.database.connection import session_scope
    from backend.app.database.models import (ROLE_SUPER_ADMIN, AdapterVersion, DatasetUpload, DatasetVersion, Institution, Role,
                                             User, utcnow)

    with session_scope() as db:
        inst = db.scalar(select(Institution).where(Institution.name == args.name))
        if inst is None:
            raise SystemExit(f"College '{args.name}' not found. Run: python scripts/manage.py seed-demo")
        inst.is_demo = True
        accounts = {args.admin_email: "college admin", args.student_email: "student"}
        for email, label in accounts.items():
            user = db.scalar(select(User).where(User.email == email, User.institution_id == inst.id))
            if user is None:
                raise SystemExit(f"Demo {label} {email} not found in '{inst.name}'.")
            user.is_demo, user.is_active = True, True
            user.email_verified_at = user.email_verified_at or utcnow()
        demo_super = db.scalar(select(User).where(User.email == args.super_email))
        if demo_super is None:
            role = db.scalar(select(Role).where(Role.name == ROLE_SUPER_ADMIN))
            # No usable password: reachable through Quick Demo Access only.
            demo_super = User(institution_id=None, role_id=role.id, email=args.super_email, full_name="Demo Platform Admin",
                              password_hash=hash_password(secrets.token_urlsafe(32)), email_verified_at=utcnow(), is_demo=True)
            db.add(demo_super)
        elif demo_super.role_name != ROLE_SUPER_ADMIN:
            raise SystemExit(f"{args.super_email} exists and is not a super admin account.")
        demo_super.is_demo = True
        db.flush()
        inst.configuration = {**(inst.configuration or {}), "demo_baseline": {
            "published_version_id": inst.published_version_id,
            "version_ids": list(db.scalars(select(DatasetVersion.id).where(DatasetVersion.institution_id == inst.id))),
            "upload_ids": list(db.scalars(select(DatasetUpload.id).where(DatasetUpload.institution_id == inst.id))),
            "adapter_ids": list(db.scalars(select(AdapterVersion.id).where(AdapterVersion.institution_id == inst.id))),
            "user_ids": list(db.scalars(select(User.id).where(User.institution_id == inst.id))),
            "domains": inst.allowed_email_domains,
            "require_student_id": inst.require_student_id,
            "recorded_at": utcnow().isoformat(),
        }}
        print(f"Demo college: {inst.name} (id {inst.id}); baseline recorded")
        print(f"Demo accounts: student {args.student_email}, college admin {args.admin_email}, super admin {args.super_email}")
    print("Enable the sign-in page buttons with DEMO_ACCESS_ENABLED=true in .env and restart the backend.")


def register_adapter(args: argparse.Namespace) -> None:
    """Record an adapter that was trained with `models.lora.train --from-file` so the platform can use it."""
    from backend.app.database.connection import session_scope
    from backend.app.database.models import AdapterVersion, DatasetUpload, DatasetVersion, utcnow

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if "merge" not in manifest:
        raise SystemExit("The adapter has not been merged and registered with Ollama yet.")
    with session_scope() as db:
        # The adapter belongs to the dataset version that was built from the same source file.
        version = db.scalar(select(DatasetVersion).join(DatasetUpload, DatasetUpload.id == DatasetVersion.upload_id)
                            .where(DatasetVersion.institution_id == args.institution_id, DatasetUpload.sha256 == manifest["source_sha256"])
                            .order_by(DatasetVersion.id.desc()))
        if version is None:
            raise SystemExit("No dataset version of this institution was built from the file the adapter was trained on.")
        existing = db.scalar(select(AdapterVersion).where(AdapterVersion.institution_id == args.institution_id,
                                                          AdapterVersion.ollama_model_name == manifest["ollama_model_name"]))
        if existing:
            print(f"Adapter already registered (id {existing.id})")
            return
        number = (db.scalar(select(func.max(AdapterVersion.version_number)).where(AdapterVersion.institution_id == args.institution_id)) or 0) + 1
        for other in db.scalars(select(AdapterVersion).where(AdapterVersion.institution_id == args.institution_id, AdapterVersion.is_active.is_(True))):
            other.is_active = False
        adapter = AdapterVersion(
            institution_id=args.institution_id, version_number=number, base_model=manifest["base_model"], hf_base_model=manifest["hf_base_model"],
            trained_dataset_version_id=version.id, status="ready", is_active=True,
            adapter_path=str(Path(args.manifest).resolve().parent.relative_to(BASE_DIR)), ollama_model_name=manifest["ollama_model_name"],
            config=manifest["config"], completed_at=utcnow(),
            metrics={"history": manifest["history"], "training_seconds": manifest["training_seconds"],
                     "trainable_parameters": manifest["trainable_parameters"], "total_parameters": manifest["total_parameters"],
                     "initial_validation_loss": manifest["initial_validation_loss"], "final_validation_loss": manifest["final_validation_loss"],
                     "final_train_loss": manifest["final_train_loss"], "train_examples": manifest["train_examples"],
                     "validation_examples": manifest["validation_examples"], "training_courses": len(manifest["training_courses"]),
                     "training_course_codes": manifest["training_courses"], "hardware": manifest["hardware"], "merge": manifest["merge"]})
        db.add(adapter)
        db.flush()
        print(f"Registered adapter v{number} (id {adapter.id}) for institution {args.institution_id}, trained on dataset version {version.version_number}")


def check() -> None:
    from backend.app.database.connection import check_database
    from models.common import model_installed, ollama_status
    from shared import embedding_service

    s = get_settings()
    ok, info = check_database()
    failures = 0 if ok else 1
    print(f"MySQL            {'OK  ' if ok else 'FAIL'} {info}")
    status = asyncio.run(ollama_status())
    print(f"Ollama           {'OK  ' if status['reachable'] else 'FAIL'} {status.get('version') or status.get('error')}")
    failures += 0 if status["reachable"] else 1
    for name in (s.base_model_name, s.embedding_model_name):
        present = status["reachable"] and model_installed(status["models"], name)
        failures += 0 if present else 1
        print(f"  model {name:22} {'OK' if present else 'MISSING - run: ollama pull ' + name}")
    try:
        vec = embedding_service.embed_texts(["connectivity check"])[0]
        print(f"Embeddings       OK   {len(vec)} dimensions")
    except Exception as exc:
        failures += 1
        print(f"Embeddings       FAIL {exc}")
    try:
        n = len(embedding_service.chroma_client().list_collections())
        print(f"ChromaDB         OK   {n} collections at {s.chroma_path}")
    except Exception as exc:
        failures += 1
        print(f"ChromaDB         FAIL {exc}")
    if failures:
        raise SystemExit(1)


def main() -> None:
    import os

    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db")
    sub.add_parser("check")
    demo = sub.add_parser("seed-demo")
    demo.add_argument("--name", default="University of Illinois Urbana-Champaign")
    demo.add_argument("--domain", default="illinois.edu")
    demo.add_argument("--admin-email", default=os.environ.get("DEMO_ADMIN_EMAIL", "catalog.admin@illinois.edu"))
    demo.add_argument("--admin-password", default=os.environ.get("DEMO_ADMIN_PASSWORD"))
    demo.add_argument("--student-email", default=os.environ.get("DEMO_STUDENT_EMAIL", "demo.student@illinois.edu"))
    demo.add_argument("--student-password", default=os.environ.get("DEMO_STUDENT_PASSWORD"))
    demo.add_argument("--files", nargs="+", default=["data/raw/uiuc-prerequisites.csv", "data/raw/uiuc-catalog-2019-fa.csv"])
    dsetup = sub.add_parser("setup-demo")
    dsetup.add_argument("--name", default="University of Illinois Urbana-Champaign")
    dsetup.add_argument("--admin-email", default=os.environ.get("DEMO_ADMIN_EMAIL", "catalog.admin@illinois.edu"))
    dsetup.add_argument("--student-email", default=os.environ.get("DEMO_STUDENT_EMAIL", "demo.student@illinois.edu"))
    dsetup.add_argument("--super-email", default=os.environ.get("DEMO_SUPERADMIN_EMAIL", "demo.platform@academicadvisor.dev"))
    col = sub.add_parser("seed-college", help="create an approved college and publish its dataset files")
    col.add_argument("--name", required=True)
    col.add_argument("--domain", nargs="+", required=True, help="student email domain(s), e.g. uw.edu")
    col.add_argument("--admin-email", required=True)
    col.add_argument("--admin-name", default="Catalog Administrator")
    col.add_argument("--admin-password", default=os.environ.get("COLLEGE_ADMIN_PASSWORD"))
    col.add_argument("--website")
    col.add_argument("--country")
    col.add_argument("--files", nargs="*", default=[])
    col.add_argument("--map", nargs="*", help="override detected column mapping, e.g. Campus=extra Department=course_subject")
    reg = sub.add_parser("register-adapter")
    reg.add_argument("--manifest", required=True)
    reg.add_argument("--institution-id", type=int, required=True)
    args = parser.parse_args()
    if args.command == "init-db":
        init_db()
    elif args.command == "seed-demo":
        seed_demo(args)
    elif args.command == "seed-college":
        seed_college(args)
    elif args.command == "setup-demo":
        setup_demo(args)
    elif args.command == "register-adapter":
        register_adapter(args)
    else:
        check()


if __name__ == "__main__":
    main()
