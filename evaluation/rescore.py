"""Re-apply the current automated scorer to a finished benchmark run, without asking the models again.

    python -m evaluation.rescore --run-id 3
    python -m evaluation.rescore --run-id 2 --questions evaluation/benchmark_questions.json

Only the outputs of metrics.score_answer (correctness, hallucination, abstained, detail) are recomputed.
Answers, timings, retrieval metrics, similarity scores and human reviews are kept as they were. The questions'
gold data is not stored with the results, so it is taken from --questions or regenerated from the run's dataset
(deterministic for a dataset and seed), and each question is checked against the text that was actually asked.
The previous results file is kept as benchmark_run_<id>.before-rescore.json, and every changed verdict is listed.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from sqlalchemy import select

from backend.app.database.connection import session_scope
from backend.app.database.models import EvaluationResult, EvaluationRun, Institution, utcnow
from evaluation import metrics
from evaluation.benchmark import SEED, catalog_courses
from evaluation.build_benchmark import generate_questions
from shared.config import BASE_DIR, RESULTS_DIR

SCORED = ("correctness", "hallucination", "abstained", "detail")


def load_questions(db, run: EvaluationRun, payload: dict, questions_file: str | None) -> dict[str, dict]:
    if questions_file:
        questions = json.loads(Path(questions_file).read_text(encoding="utf-8"))["questions"]
    else:
        inst = db.get(Institution, run.institution_id)
        per_category = (run.config or {}).get("per_category", 3)
        seen = None
        if run.adapter_version_id:
            from backend.app.database.models import AdapterVersion
            adapter = db.get(AdapterVersion, run.adapter_version_id)
            seen = (adapter.metrics or {}).get("training_course_codes") if adapter else None
        courses = catalog_courses(db, run.institution_id, run.dataset_version_id)
        questions = generate_questions(courses, per_category, payload.get("seed", SEED), seen, inst.name)
    by_id = {q["id"]: q for q in questions}
    for r in payload["results"]:
        q = by_id.get(r["question_id"])
        if q is None or q["question"] != r["question"] or q["reference_answer"] != r["reference_answer"]:
            raise SystemExit(f"Question {r['question_id']} does not match what run {run.id} asked; pass the right --questions file.")
    return by_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--questions", help="saved questions JSON (default: regenerate from the run's dataset version)")
    args = parser.parse_args()

    run_file = RESULTS_DIR / "raw" / f"benchmark_run_{args.run_id}.json"
    payload = json.loads(run_file.read_text(encoding="utf-8"))
    with session_scope() as db:
        run = db.get(EvaluationRun, args.run_id)
        if run is None:
            raise SystemExit(f"Run {args.run_id} not found in the database")
        questions = load_questions(db, run, payload, args.questions)

    changes = []
    for r in payload["results"]:
        if r.get("error") or r.get("generated_answer") is None:
            continue
        q = questions[r["question_id"]]
        old = {k: r["metrics"].get(k) for k in ("correctness", "hallucination")}
        new = metrics.score_answer(q, r["generated_answer"], r["metrics"].get("semantic_similarity"))
        r["metrics"].update({k: new[k] for k in SCORED})
        if old != {k: new[k] for k in ("correctness", "hallucination")}:
            changes.append({"architecture": r["architecture"], "question_id": r["question_id"], "before": old,
                            "after": {k: new[k] for k in ("correctness", "hallucination")}})

    summary = metrics.summarise(payload["results"], payload["architectures"])
    for arch, s in payload["summary"].items():
        if s.get("status") != "COMPLETED":
            summary[arch] = s  # keep the recorded reason for architectures that did not run
    payload["summary"] = summary
    payload["rescored"] = {"at": utcnow().isoformat() + "Z", "changed": changes}

    backup = run_file.with_name(f"benchmark_run_{args.run_id}.before-rescore.json")
    if not backup.exists():
        shutil.copyfile(run_file, backup)
    run_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    with session_scope() as db:
        rows = {(x.architecture, x.question_id): x for x in db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == args.run_id))}
        for r in payload["results"]:
            row = rows.get((r["architecture"], r["question_id"]))
            if row is not None:
                row.metrics = dict(r["metrics"])
        run = db.get(EvaluationRun, args.run_id)
        run.summary = summary
        run.config = {**(run.config or {}), "rescored_at": payload["rescored"]["at"]}

    print(f"Run {args.run_id}: {len(changes)} verdicts changed (previous file kept as {backup.relative_to(BASE_DIR)})")
    for c in changes:
        print(f"  [{c['architecture']}] {c['question_id']}: {c['before']} -> {c['after']}")
    for arch, s in summary.items():
        if s.get("status") == "COMPLETED":
            a = s["automated"]
            print(f"  {arch:12} correctness={a['correctness']} hallucination={a['hallucination_rate']}")


if __name__ == "__main__":
    main()
