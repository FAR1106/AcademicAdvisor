"""Benchmark runner: the same questions through Prompt-Only, RAG, PEFT-LoRA and Hybrid.

Every architecture gets identical questions, generation settings, seed and hardware.
Each answer is stored with its question id, architecture, model, dataset version,
adapter version, reference answer, timings, resource usage and any error. An
architecture that cannot run (for example no trained adapter) produces no rows and is
reported as PENDING; no numbers are ever filled in for it.

    python -m evaluation.benchmark --institution-id 1
    python -m evaluation.benchmark --institution-id 1 --architectures prompt_only,rag --per-category 2
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

from sqlalchemy import select

from backend.app.catalog.service import PublishedCatalog
from backend.app.database.connection import session_scope
from backend.app.database.models import (AdapterVersion, Course, DatasetVersion, EvaluationResult, EvaluationRun,
                                         Institution, utcnow)
from backend.app.models import service as model_service
from evaluation import metrics
from evaluation.build_benchmark import generate_questions
from evaluation.latency_profiler import GpuSampler, ResourceSampler
from models import registry
from shared import embedding_service
from shared.config import ARCHITECTURES, BASE_DIR, RESULTS_DIR
from shared.utilities import code_key, find_course_codes

QUESTIONS_FILE = BASE_DIR / "evaluation" / "benchmark_questions.json"
SEED = 2026


def catalog_courses(db, institution_id: int, version_id: int) -> list[dict]:
    rows = db.scalars(select(Course).where(Course.institution_id == institution_id, Course.dataset_version_id == version_id)).all()
    return [{"course_code": c.course_code, "course_title": c.course_title, "description": c.description, "credits": c.credits,
             "department": c.department, "academic_period": c.academic_period,
             "prerequisites": [{"course_code": r.prerequisite_course_code, "relationship_type": r.relationship_type, "group_id": r.group_id}
                               for r in c.requisites if r.kind == "prerequisite"]} for c in rows]


def questions_for(db, institution: Institution, per_category: int, seed: int = SEED) -> list[dict]:
    """Benchmark questions for the institution's published dataset (deterministic for a given dataset and seed)."""
    if institution.published_version_id is None:
        raise ValueError("The institution has no published dataset")
    adapter = model_service.active_adapter(db, institution.id)
    seen = (adapter.metrics or {}).get("training_course_codes") if adapter else None
    return generate_questions(catalog_courses(db, institution.id, institution.published_version_id), per_category, seed, seen, institution.name)


def create_run(db, institution: Institution, architectures: list[str], questions: list[dict], user_id: int | None, config: dict) -> EvaluationRun:
    adapter = model_service.active_adapter(db, institution.id)
    run = EvaluationRun(institution_id=institution.id, started_by=user_id, status="pending", architectures=architectures,
                        dataset_version_id=institution.published_version_id, adapter_version_id=adapter.id if adapter else None,
                        config={**config, "questions": questions}, question_count=len(questions),
                        total_items=len(questions) * len(architectures))
    db.add(run)
    db.flush()
    return run


def _embedding_scores(question: dict, answer: str) -> dict:
    """Relevance (question vs answer) and semantic similarity (answer vs reference) from embeddings."""
    try:
        q, a, r = embedding_service.embed_texts([question["question"] if not question.get("setup_question")
                                                 else f"{question['setup_question']} {question['question']}",
                                                 answer, question["reference_answer"]], prefix="")
    except Exception:
        return {"relevance": None, "semantic_similarity": None}
    return {"relevance": metrics.cosine(q, a), "semantic_similarity": metrics.cosine(a, r)}


async def _answer(arch: str, institution_id: int, question: dict, gpu: GpuSampler) -> tuple[dict, dict, dict | None]:
    """Returns (final event, resource usage, setup-turn event for follow-up questions)."""
    with session_scope() as db:
        inst = db.get(Institution, institution_id)
        history: list[dict] = []
        req = model_service.build_request(db, inst, question.get("setup_question") or question["question"], history, seed=SEED)
    catalog = PublishedCatalog(institution_id, req.dataset_version_id) if arch in registry.USES_RETRIEVAL and req.dataset_version_id else None
    if arch in registry.USES_RETRIEVAL and catalog is None:
        catalog = PublishedCatalog(institution_id, 0)
    setup_event = None
    if question.get("setup_question"):
        setup_event = await registry.collect(arch, req, catalog)
        if setup_event["type"] != "done":
            return setup_event, {}, setup_event
        req.history = [{"role": "user", "content": question["setup_question"]}, {"role": "assistant", "content": setup_event["answer"]}]
        req.question = question["question"]
    sampler = ResourceSampler(gpu)
    sampler.start()
    final = await registry.collect(arch, req, catalog)
    return final, sampler.stop(), setup_event


def availability(db, institution: Institution, arch: str) -> str | None:
    """None if the architecture can run, otherwise the reason it is pending."""
    if arch in registry.USES_RETRIEVAL and institution.published_version_id is None:
        return "no published dataset"
    if arch in registry.USES_ADAPTER and model_service.active_adapter(db, institution.id) is None:
        return "no trained adapter"
    return None


async def execute(run_id: int) -> dict:
    """Run a benchmark that was created with create_run(). Safe to call from a background thread's event loop."""
    with session_scope() as db:
        run = db.get(EvaluationRun, run_id)
        institution_id, architectures = run.institution_id, list(run.architectures)
        questions = run.config["questions"]
        run.status = "running"
        inst = db.get(Institution, institution_id)
        pending = {a: availability(db, inst, a) for a in architectures}
        version = db.get(DatasetVersion, run.dataset_version_id) if run.dataset_version_id else None
        adapter = db.get(AdapterVersion, run.adapter_version_id) if run.adapter_version_id else None
        context = {"institution": inst.name, "dataset_version_number": version.version_number if version else None,
                   "adapter_version_number": adapter.version_number if adapter else None}
    gpu = GpuSampler()
    gpu.start()
    results: list[dict] = []
    done = 0
    try:
        for arch in architectures:
            if pending[arch]:
                done += len(questions)
                continue
            # Warm-up so the first timed question does not pay the model load. Cold start is measured by latency_profiler.py.
            await _answer(arch, institution_id, {"question": "Hello", "reference_answer": ""}, gpu)
            for question in questions:
                with session_scope() as db:
                    if db.get(EvaluationRun, run_id).status == "cancelled":
                        raise asyncio.CancelledError
                final, resources, _ = await _answer(arch, institution_id, question, gpu)
                ok = final["type"] == "done"
                answer = final.get("answer", "") if ok else ""
                sources = final.get("sources", [])
                row_metrics: dict = {}
                if ok:
                    emb = _embedding_scores(question, answer)
                    scored = metrics.score_answer(question, answer, emb["semantic_similarity"])
                    row_metrics = {**scored, **emb, "token_f1": metrics.token_f1(answer, question["reference_answer"])}
                    if arch in registry.USES_RETRIEVAL:
                        # Faithfulness: share of course codes in the answer that occur in the retrieved records
                        # (or the question). The pipeline's grounding check has already found the ones that do not.
                        ungrounded = (final.get("validation") or {}).get("ungrounded_codes", [])
                        mentioned = {code_key(c) for c in find_course_codes(answer)}
                        row_metrics.update(metrics.retrieval_metrics(question, sources))
                        row_metrics["context_faithfulness"] = round(1 - len(ungrounded) / len(mentioned), 4) if mentioned else 1.0
                        row_metrics["ungrounded_codes"] = ungrounded
                record = {
                    "question_id": question["id"], "category": question["category"], "architecture": arch,
                    "model_name": final.get("model"), "dataset_version_id": final.get("dataset_version_id"),
                    "adapter_version_id": final.get("adapter_version_id"), "question": question["question"],
                    "setup_question": question.get("setup_question"), "reference_answer": question["reference_answer"],
                    "generated_answer": answer or None, "metrics": row_metrics, "timings": final.get("timings", {}),
                    "retrieved": sources, "resources": resources, "lora_seen": question.get("lora_seen"),
                    "error": None if ok else final.get("message", "Unknown error"), "timestamp": utcnow().isoformat() + "Z"}
                results.append(record)
                done += 1
                with session_scope() as db:
                    db.add(EvaluationResult(run_id=run_id, institution_id=institution_id, **{
                        k: record[k] for k in ("question_id", "category", "architecture", "model_name", "question", "reference_answer",
                                               "generated_answer", "metrics", "timings", "retrieved", "resources", "error")}))
                    db.get(EvaluationRun, run_id).completed_items = done
                t = record["timings"]
                print(f"[{arch}] {question['id']}: correctness={row_metrics.get('correctness')} halluc={row_metrics.get('hallucination')} "
                      f"total={t.get('total_ms')}ms ttft={t.get('ttft_ms')}ms {'ERROR: ' + record['error'] if record['error'] else ''}", flush=True)
        summary = metrics.summarise(results, architectures)
        for arch, reason in pending.items():
            if reason:
                summary[arch] = {"status": "PENDING", "reason": reason}
        status, error = "completed", None
    except asyncio.CancelledError:
        summary, status, error = metrics.summarise(results, architectures), "cancelled", "Cancelled"
    except Exception as exc:
        summary, status, error = metrics.summarise(results, architectures), "failed", f"{type(exc).__name__}: {exc}"[:1000]
    finally:
        gpu.stop()

    out_dir = RESULTS_DIR / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"benchmark_run_{run_id}.json"
    payload = {"run_id": run_id, "status": status, **context, "institution_id": institution_id, "architectures": architectures,
               "seed": SEED, "question_count": len(questions), "summary": summary, "results": results}
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with session_scope() as db:
        run = db.get(EvaluationRun, run_id)
        run.status, run.summary, run.error, run.completed_at = status, summary, error, utcnow()
        run.completed_items = done
        run.config = {**run.config, "results_file": str(out_file.relative_to(BASE_DIR))}
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the four-architecture benchmark")
    parser.add_argument("--institution-id", type=int, required=True)
    parser.add_argument("--architectures", default=",".join(ARCHITECTURES))
    parser.add_argument("--per-category", type=int, default=3)
    parser.add_argument("--questions", help="JSON file of questions (default: generate from the published dataset)")
    parser.add_argument("--save-questions", action="store_true", help=f"Write the generated questions to {QUESTIONS_FILE.name}")
    args = parser.parse_args()
    architectures = [a for a in args.architectures.split(",") if a]
    unknown = set(architectures) - set(ARCHITECTURES)
    if unknown:
        parser.error(f"Unknown architectures: {unknown}")
    with session_scope() as db:
        inst = db.get(Institution, args.institution_id)
        if inst is None:
            parser.error("Institution not found")
        questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))["questions"] if args.questions \
            else questions_for(db, inst, args.per_category)
        if args.save_questions:
            QUESTIONS_FILE.write_text(json.dumps({
                "description": "Benchmark questions with gold answers generated from the published catalog by evaluation/build_benchmark.py. "
                               "Wordings are reserved for evaluation and are not used in LoRA training data.",
                "institution": inst.name, "dataset_version_id": inst.published_version_id, "seed": SEED,
                "per_category": args.per_category, "questions": questions}, indent=2, ensure_ascii=False), encoding="utf-8")
        run = create_run(db, inst, architectures, questions, None, {"per_category": args.per_category, "source": "cli"})
        run_id = run.id
    started = time.time()
    payload = asyncio.run(execute(run_id))
    print(f"\nRun {run_id} {payload['status']} in {(time.time() - started) / 60:.1f} min")
    for arch, s in payload["summary"].items():
        if s["status"] != "COMPLETED":
            print(f"  {arch:12} {s['status']} {s.get('reason', '')}")
        else:
            a, lat = s["automated"], s["latency"]
            print(f"  {arch:12} correctness={a['correctness']} hallucination={a['hallucination_rate']} "
                  f"mean_latency={lat['mean_total_ms']}ms mean_ttft={lat['mean_ttft_ms']}ms")


if __name__ == "__main__":
    main()
