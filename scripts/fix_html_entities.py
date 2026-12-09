"""One-off repair: decode HTML entities (e.g. "&amp;") in course records that were stored before dataset cleaning
decoded them, and re-embed only the affected retrieval documents so search matches the corrected text.

    python scripts/fix_html_entities.py            # report only
    python scripts/fix_html_entities.py --apply    # fix
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import or_, select  # noqa: E402

from backend.app.database.connection import session_scope  # noqa: E402
from backend.app.database.models import Course, Prerequisite  # noqa: E402
from shared import embedding_service  # noqa: E402
from shared.utilities import chunked, sha256_text  # noqa: E402

FIELDS = ("course_title", "description", "prerequisite_text", "corequisite_text", "document_text")
ENTITY = re.compile(r"&(#\d+|#x[0-9a-fA-F]+|[a-zA-Z]{2,8});")


def has_entity(value) -> bool:
    return isinstance(value, str) and bool(ENTITY.search(value))


def fix(value):
    return html.unescape(value) if has_entity(value) else value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changed_docs: dict[tuple[int, int], list[tuple[str, str, str]]] = {}
    with session_scope() as db:
        candidates = db.scalars(select(Course).where(or_(*[getattr(Course, f).like("%&%;%") for f in FIELDS]))).all()
        rows = [c for c in candidates if any(has_entity(getattr(c, f)) for f in FIELDS)]
        print(f"{len(rows)} course records contain HTML entities")
        for c in rows:
            for f in FIELDS:
                setattr(c, f, fix(getattr(c, f)))
            c.extra = {k: fix(v) for k, v in (c.extra or {}).items()}
            c.document_hash = sha256_text(c.document_text)
            changed_docs.setdefault((c.institution_id, c.dataset_version_id), []).append((f"v{c.dataset_version_id}:{c.code_key}", c.document_text, c.document_hash))
        for p in db.scalars(select(Prerequisite).where(Prerequisite.source_text.like("%&%;%"))):
            p.source_text = fix(p.source_text)
        if not args.apply:
            db.rollback()
            print("Report only. Run with --apply to fix.")
            return
    for (inst_id, version_id), docs in changed_docs.items():
        collection = embedding_service.get_collection(inst_id)
        for batch in chunked(docs, 64):
            ids = [d[0] for d in batch]
            existing = collection.get(ids=ids, include=["metadatas"])
            metas = {i: m for i, m in zip(existing["ids"], existing["metadatas"])}
            batch = [d for d in batch if d[0] in metas]
            if not batch:
                continue
            vectors = embedding_service.embed_texts([d[1] for d in batch])
            collection.update(ids=[d[0] for d in batch], embeddings=vectors, documents=[d[1] for d in batch],
                              metadatas=[{**metas[d[0]], "document_hash": d[2]} for d in batch])
        print(f"institution {inst_id}, dataset version {version_id}: {len(docs)} documents corrected and re-embedded")


if __name__ == "__main__":
    main()
