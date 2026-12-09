"""Embeddings (nomic-embed-text through Ollama) and the per-institution ChromaDB index.

One collection per institution. Every vector carries its dataset_version_id, and every
query filters on the published version, so superseded or unpublished records are never
returned. Vectors are reused across versions when a document's text is unchanged.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

import httpx

from shared.config import get_settings
from shared.utilities import chunked

DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "


class EmbeddingError(RuntimeError):
    pass


@dataclass
class IndexDocument:
    doc_id: str
    text: str
    doc_hash: str
    metadata: dict


@dataclass
class IndexReport:
    total: int = 0
    embedded: int = 0
    reused: int = 0
    seconds: float = 0.0
    verified: bool = False
    embedding_model: str = ""
    detail: dict = field(default_factory=dict)


_http: httpx.Client | None = None
_chroma = None
_lock = threading.Lock()
_query_cache: "OrderedDict[str, list[float]]" = OrderedDict()
_QUERY_CACHE_SIZE = 512


def _client() -> httpx.Client:
    global _http
    if _http is None:
        s = get_settings()
        _http = httpx.Client(base_url=s.ollama_base_url, timeout=httpx.Timeout(s.inference_timeout_seconds, connect=5))
    return _http


def embed_texts(texts: list[str], prefix: str = DOC_PREFIX) -> list[list[float]]:
    """Embed a batch with one request. Raises EmbeddingError on failure."""
    if not texts:
        return []
    s = get_settings()
    try:
        resp = _client().post("/api/embed", json={
            "model": s.embedding_model_name, "input": [prefix + t for t in texts], "keep_alive": s.ollama_keep_alive, "truncate": True})
        resp.raise_for_status()
        vectors = resp.json().get("embeddings") or []
    except (httpx.HTTPError, ValueError) as exc:
        raise EmbeddingError(f"Embedding request failed: {exc}") from exc
    if len(vectors) != len(texts) or any(not v for v in vectors):
        raise EmbeddingError(f"Embedding model returned {len(vectors)} vectors for {len(texts)} texts.")
    return vectors


def embed_query(text: str) -> tuple[list[float], bool]:
    """Returns (vector, served_from_cache). Identical queries are embedded once."""
    key = f"{get_settings().embedding_model_name}\x1f{text.strip().lower()}"
    with _lock:
        if key in _query_cache:
            _query_cache.move_to_end(key)
            return _query_cache[key], True
    vector = embed_texts([text.strip()], prefix=QUERY_PREFIX)[0]
    with _lock:
        _query_cache[key] = vector
        while len(_query_cache) > _QUERY_CACHE_SIZE:
            _query_cache.popitem(last=False)
    return vector, False


# ------------------------------------------------------------------ ChromaDB


def chroma_client():
    global _chroma
    with _lock:
        if _chroma is None:
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            path = get_settings().chroma_path
            path.mkdir(parents=True, exist_ok=True)
            _chroma = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        return _chroma


def reset_chroma() -> None:
    global _chroma
    with _lock:
        _chroma = None
        _query_cache.clear()


def collection_name(institution_id: int) -> str:
    return f"institution_{int(institution_id)}"


def get_collection(institution_id: int):
    return chroma_client().get_or_create_collection(collection_name(institution_id), metadata={"hnsw:space": "cosine"})


def _existing_vectors(collection, wanted_hashes: set[str], model: str) -> dict[str, list[float]]:
    """document_hash -> vector for documents already embedded with the same model."""
    found: dict[str, list[float]] = {}
    total = collection.count()
    offset, page = 0, 2000
    while offset < total and len(found) < len(wanted_hashes):
        batch = collection.get(limit=page, offset=offset, include=["metadatas", "embeddings"])
        for meta, vec in zip(batch["metadatas"], batch["embeddings"]):
            h = (meta or {}).get("document_hash")
            if h in wanted_hashes and h not in found and (meta or {}).get("embedding_model") == model:
                found[h] = list(vec)
        offset += page
    return found


def index_version(institution_id: int, version_id: int, documents: list[IndexDocument],
                  progress: Callable[[int, int, int], None] | None = None) -> IndexReport:
    """Embed (or reuse) and store all documents of one dataset version, then verify the result.

    On any failure the partially written vectors of this version are removed and the
    error is re-raised, so a version can never be half indexed.
    """
    s = get_settings()
    model = s.embedding_model_name
    collection = get_collection(institution_id)
    started = time.perf_counter()
    report = IndexReport(total=len(documents), embedding_model=model)
    try:
        collection.delete(where={"dataset_version_id": version_id})  # clean re-index
        reusable = _existing_vectors(collection, {d.doc_hash for d in documents}, model)
        vectors: dict[str, list[float]] = {}
        pending = [d for d in documents if d.doc_hash not in reusable]
        # identical text inside this version is embedded once
        unique_pending = list({d.doc_hash: d for d in pending}.values())
        done = 0
        for batch in chunked(unique_pending, s.embedding_batch_size):
            try:
                embs = embed_texts([d.text for d in batch])
            except EmbeddingError:
                time.sleep(1.0)  # one retry per batch, then give up on the whole job
                embs = embed_texts([d.text for d in batch])
            for d, e in zip(batch, embs):
                vectors[d.doc_hash] = e
            done += len(batch)
            if progress:
                progress(done, len(unique_pending), len(reusable))
        report.embedded = len(unique_pending)
        report.reused = len(documents) - len(pending)
        vectors.update(reusable)

        for batch in chunked(documents, 1000):
            collection.upsert(
                ids=[d.doc_id for d in batch],
                embeddings=[vectors[d.doc_hash] for d in batch],
                documents=[d.text for d in batch],
                metadatas=[{**d.metadata, "institution_id": institution_id, "dataset_version_id": version_id,
                            "document_hash": d.doc_hash, "embedding_model": model} for d in batch],
            )
        report.detail = verify_version(institution_id, version_id, documents)
        report.verified = report.detail["ok"]
        if not report.verified:
            raise EmbeddingError(f"Index verification failed: {report.detail}")
    except Exception:
        try:
            collection.delete(where={"dataset_version_id": version_id})
        except Exception:
            pass
        raise
    report.seconds = round(time.perf_counter() - started, 2)
    return report


def version_vector_count(institution_id: int, version_id: int) -> int:
    got = get_collection(institution_id).get(where={"dataset_version_id": version_id}, include=[])
    return len(got["ids"])


def verify_version(institution_id: int, version_id: int, documents: list[IndexDocument]) -> dict:
    """Count check plus a retrieval probe: a stored document must be its own nearest neighbour."""
    count = version_vector_count(institution_id, version_id)
    probe_ok = True
    if documents:
        probe = documents[len(documents) // 2]
        collection = get_collection(institution_id)
        stored = collection.get(ids=[probe.doc_id], include=["embeddings"])
        if len(stored["ids"]) != 1:
            probe_ok = False
        else:
            hits = collection.query(query_embeddings=[list(stored["embeddings"][0])], n_results=1,
                                    where={"dataset_version_id": version_id}, include=["metadatas"])
            top = hits["metadatas"][0][0] if hits["ids"][0] else {}
            probe_ok = top.get("document_hash") == probe.doc_hash
    return {"ok": count == len(documents) and probe_ok, "expected": len(documents), "stored": count, "probe_ok": probe_ok}


def delete_version(institution_id: int, version_id: int) -> None:
    get_collection(institution_id).delete(where={"dataset_version_id": version_id})


def delete_institution(institution_id: int) -> None:
    try:
        chroma_client().delete_collection(collection_name(institution_id))
    except Exception:
        pass


def search(institution_id: int, version_id: int, query_vector: list[float], k: int) -> list[dict]:
    """Nearest documents of one institution's published version."""
    collection = get_collection(institution_id)
    res = collection.query(query_embeddings=[query_vector], n_results=k,
                           where={"dataset_version_id": version_id}, include=["documents", "metadatas", "distances"])
    hits = []
    for doc_id, text, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({"doc_id": doc_id, "text": text, "metadata": meta, "similarity": round(1 - float(dist), 4)})
    return hits
