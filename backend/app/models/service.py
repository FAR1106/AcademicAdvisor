"""Model, adapter and architecture status for an institution."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.database.models import AdapterVersion, DatasetVersion, Institution, ModelConfiguration
from models.common import AdapterInfo, AdvisorRequest, model_installed
from shared import embedding_service
from shared.config import ARCHITECTURE_LABELS, get_settings

DESCRIPTIONS = {
    "prompt_only": "Base model with a system prompt only. No catalog access. The baseline.",
    "rag": "Base model answering from catalog records retrieved for each question.",
    "lora": "Base model with a LoRA adapter fine-tuned on the catalog. No retrieval.",
    "hybrid": "LoRA-adapted model answering from retrieved catalog records.",
}


def active_adapter(db: Session, institution_id: int) -> AdapterVersion | None:
    return db.scalar(select(AdapterVersion).where(AdapterVersion.institution_id == institution_id, AdapterVersion.is_active.is_(True),
                                                  AdapterVersion.status == "ready"))


def adapter_info(adapter: AdapterVersion | None) -> AdapterInfo | None:
    if adapter is None or not adapter.ollama_model_name:
        return None
    return AdapterInfo(adapter.id, adapter.version_number, adapter.ollama_model_name, adapter.trained_dataset_version_id)


def model_config(db: Session, institution_id: int) -> ModelConfiguration:
    cfg = db.scalar(select(ModelConfiguration).where(ModelConfiguration.institution_id == institution_id))
    if cfg is None:
        s = get_settings()
        cfg = ModelConfiguration(institution_id=institution_id, base_model=s.base_model_name, embedding_model=s.embedding_model_name,
                                 default_architecture="rag", temperature=s.llm_temperature,
                                 max_generation_tokens=s.max_generation_tokens, context_length=s.context_length,
                                 retrieval_top_k=s.retrieval_top_k)
        db.add(cfg)
        db.commit()
    return cfg


def build_request(db: Session, institution: Institution, question: str, history: list[dict], seed: int | None = None) -> AdvisorRequest:
    """Everything an architecture needs, resolved for one institution."""
    cfg = model_config(db, institution.id)
    version = db.get(DatasetVersion, institution.published_version_id) if institution.published_version_id else None
    return AdvisorRequest(
        question=question, institution_id=institution.id, institution_name=institution.name, history=history,
        dataset_version_id=version.id if version else None, dataset_version_number=version.version_number if version else None,
        adapter=adapter_info(active_adapter(db, institution.id)), top_k=cfg.retrieval_top_k, temperature=cfg.temperature,
        max_tokens=cfg.max_generation_tokens, context_length=cfg.context_length, seed=seed)


def adapter_view(adapter: AdapterVersion, published_version_id: int | None, versions: dict[int, int]) -> dict:
    if adapter.status != "ready":
        freshness = "not_ready"
    elif published_version_id is None or adapter.trained_dataset_version_id is None:
        freshness = "unknown"
    else:
        freshness = "current" if adapter.trained_dataset_version_id == published_version_id else "outdated"
    return {"id": adapter.id, "version_number": adapter.version_number, "status": adapter.status, "is_active": adapter.is_active,
            "base_model": adapter.base_model, "hf_base_model": adapter.hf_base_model, "ollama_model_name": adapter.ollama_model_name,
            "trained_dataset_version_id": adapter.trained_dataset_version_id,
            "trained_dataset_version_number": versions.get(adapter.trained_dataset_version_id),
            "freshness": freshness, "config": adapter.config or {}, "metrics": adapter.metrics or {}, "error": adapter.error,
            "created_at": adapter.created_at.isoformat() + "Z",
            "completed_at": adapter.completed_at.isoformat() + "Z" if adapter.completed_at else None}


def institution_status(db: Session, institution: Institution, ollama: dict) -> dict:
    """Architecture availability, dataset/index state and adapter freshness for one institution."""
    s = get_settings()
    cfg = model_config(db, institution.id)
    versions = {v.id: v.version_number for v in db.scalars(select(DatasetVersion).where(DatasetVersion.institution_id == institution.id))}
    published = db.get(DatasetVersion, institution.published_version_id) if institution.published_version_id else None
    adapter = active_adapter(db, institution.id)
    installed = ollama.get("models", [])
    base_ok = ollama.get("reachable", False) and model_installed(installed, cfg.base_model)
    embed_ok = ollama.get("reachable", False) and model_installed(installed, cfg.embedding_model)

    index = {"status": "no_dataset", "vectors": 0, "expected": 0}
    if published is not None:
        try:
            vectors = embedding_service.version_vector_count(institution.id, published.id)
            index = {"status": "ready" if vectors == published.course_count else "incomplete", "vectors": vectors,
                     "expected": published.course_count, "embedding_model": published.embedding_model}
        except Exception as exc:
            index = {"status": "error", "error": str(exc)[:200], "vectors": 0, "expected": published.course_count}

    adapter_ok = adapter is not None and ollama.get("reachable", False) and model_installed(installed, adapter.ollama_model_name or "")
    a_view = adapter_view(adapter, institution.published_version_id, versions) if adapter else None
    retrieval_ok = base_ok and embed_ok and index["status"] == "ready"

    def reason(ok: bool, *checks: tuple[bool, str]) -> str | None:
        return None if ok else next((msg for passed, msg in checks if not passed), "Unavailable")

    base_checks = (ollama.get("reachable", False), "Ollama is not reachable"), (base_ok, f"Model {cfg.base_model} is not installed in Ollama")
    retrieval_checks = (*base_checks, (embed_ok, f"Embedding model {cfg.embedding_model} is not installed"),
                        (published is not None, "No dataset has been published"), (index["status"] == "ready", "The retrieval index is not ready"))
    adapter_checks = ((ollama.get("reachable", False), "Ollama is not reachable"), (adapter is not None, "No LoRA adapter has been trained"),
                      (adapter_ok, "The adapter model is not registered in Ollama"))
    availability = {
        "prompt_only": (base_ok, reason(base_ok, *base_checks)),
        "rag": (retrieval_ok, reason(retrieval_ok, *retrieval_checks)),
        "lora": (adapter_ok, reason(adapter_ok, *adapter_checks)),
        "hybrid": (adapter_ok and retrieval_ok, reason(adapter_ok and retrieval_ok, *adapter_checks, *retrieval_checks)),
    }
    architectures = []
    for key, label in ARCHITECTURE_LABELS.items():
        ok, why = availability[key]
        uses_adapter, uses_retrieval = key in ("lora", "hybrid"), key in ("rag", "hybrid")
        architectures.append({
            "key": key, "label": label, "description": DESCRIPTIONS[key], "available": ok, "unavailable_reason": why,
            "model": (adapter.ollama_model_name if adapter and uses_adapter else None) if uses_adapter else cfg.base_model,
            "base_model": cfg.base_model, "uses_retrieval": uses_retrieval, "uses_adapter": uses_adapter,
            "retrieval_top_k": cfg.retrieval_top_k if uses_retrieval else None,
            "dataset_version_number": published.version_number if published and uses_retrieval else None,
            "adapter_version_number": adapter.version_number if adapter and uses_adapter else None,
            "adapter_freshness": a_view["freshness"] if a_view and uses_adapter else None,
            "adapter_trained_dataset_version_number": a_view["trained_dataset_version_number"] if a_view and uses_adapter else None,
        })
    return {
        "architectures": architectures,
        "default_architecture": cfg.default_architecture,
        "configuration": {"base_model": cfg.base_model, "embedding_model": cfg.embedding_model, "temperature": cfg.temperature,
                          "max_generation_tokens": cfg.max_generation_tokens, "context_length": cfg.context_length,
                          "retrieval_top_k": cfg.retrieval_top_k, "default_architecture": cfg.default_architecture,
                          "hf_base_model": s.hf_base_model},
        "ollama": ollama,
        "dataset": {"published_version_id": published.id if published else None,
                    "published_version_number": published.version_number if published else None,
                    "course_count": published.course_count if published else 0,
                    "published_at": published.published_at.isoformat() + "Z" if published and published.published_at else None},
        "index": index,
        "active_adapter": a_view,
    }
