"""Human review of benchmark answers, kept separate from the automated metrics.

    python -m evaluation.human_review export --run-id 3        # writes results/processed/human_review_run_3.csv
    # fill in human_correctness (0, 0.5 or 1), human_hallucination (yes/no) and human_notes, then:
    python -m evaluation.human_review import --run-id 3
    python -m evaluation.human_review report --run-id 3

Scores can also be entered in the web interface (Evaluation > run > Review).
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from sqlalchemy import select

from backend.app.database.connection import session_scope
from backend.app.database.models import EvaluationResult, EvaluationRun, utcnow
from evaluation import metrics
from shared.config import RESULTS_DIR

FIELDS = ["result_id", "architecture", "question_id", "category", "question", "reference_answer", "generated_answer", "error",
          "automated_correctness", "automated_hallucination", "human_correctness", "human_hallucination", "human_notes"]


def sheet_path(run_id: int) -> Path:
    return RESULTS_DIR / "processed" / f"human_review_run_{run_id}.csv"


def export(run_id: int) -> Path:
    path = sheet_path(run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with session_scope() as db:
        rows = db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == run_id).order_by(EvaluationResult.question_id,
                                                                                                   EvaluationResult.architecture)).all()
        if not rows:
            raise SystemExit(f"Run {run_id} has no results")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            for r in rows:
                writer.writerow({
                    "result_id": r.id, "architecture": r.architecture, "question_id": r.question_id, "category": r.category,
                    "question": r.question, "reference_answer": r.reference_answer, "generated_answer": r.generated_answer or "",
                    "error": r.error or "", "automated_correctness": (r.metrics or {}).get("correctness"),
                    "automated_hallucination": (r.metrics or {}).get("hallucination"),
                    "human_correctness": "" if r.human_correctness is None else r.human_correctness,
                    "human_hallucination": "" if r.human_hallucination is None else ("yes" if r.human_hallucination else "no"),
                    "human_notes": r.human_notes or ""})
    return path


def parse_scores(row: dict) -> tuple[float | None, bool | None]:
    raw_c, raw_h = (row.get("human_correctness") or "").strip(), (row.get("human_hallucination") or "").strip().lower()
    correctness = None
    if raw_c:
        correctness = float(raw_c)
        if not 0 <= correctness <= 1:
            raise ValueError(f"human_correctness must be between 0 and 1 (result {row.get('result_id')})")
    hallucination = {"yes": True, "y": True, "true": True, "1": True, "no": False, "n": False, "false": False, "0": False}.get(raw_h)
    if raw_h and hallucination is None:
        raise ValueError(f"human_hallucination must be yes or no (result {row.get('result_id')})")
    return correctness, hallucination


def import_scores(run_id: int) -> int:
    path = sheet_path(run_id)
    if not path.exists():
        raise SystemExit(f"{path} not found. Export it first.")
    updated = 0
    with open(path, newline="", encoding="utf-8-sig") as fh, session_scope() as db:
        for row in csv.DictReader(fh):
            correctness, hallucination = parse_scores(row)
            if correctness is None and hallucination is None:
                continue
            result = db.get(EvaluationResult, int(row["result_id"]))
            if result is None or result.run_id != run_id:
                continue
            result.human_correctness, result.human_hallucination = correctness, hallucination
            result.human_notes = (row.get("human_notes") or "").strip() or None
            result.reviewed_at = utcnow()
            updated += 1
    return updated


def report(run_id: int) -> dict:
    with session_scope() as db:
        run = db.get(EvaluationRun, run_id)
        if run is None:
            raise SystemExit(f"Run {run_id} not found")
        rows = db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == run_id)).all()
        data = [{"architecture": r.architecture, "category": r.category, "metrics": r.metrics or {}, "timings": r.timings or {},
                 "resources": r.resources or {}, "error": r.error, "human_correctness": r.human_correctness,
                 "human_hallucination": r.human_hallucination} for r in rows]
        summary = metrics.summarise(data, run.architectures)
    print(f"{'Architecture':13} {'Reviewed':>9} {'Human correct':>14} {'Human halluc.':>14} {'Auto correct':>13} {'Auto halluc.':>13}")
    for arch, s in summary.items():
        if s["status"] != "COMPLETED":
            print(f"{arch:13} {s['status']}")
            continue
        h, a = s["human"], s["automated"]
        fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
        print(f"{arch:13} {h['reviewed']:>9} {fmt(h['correctness']):>14} {fmt(h['hallucination_rate']):>14} "
              f"{fmt(a['correctness']):>13} {fmt(a['hallucination_rate']):>13}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["export", "import", "report"])
    parser.add_argument("--run-id", type=int, required=True)
    args = parser.parse_args()
    if args.command == "export":
        print(f"Review sheet written to {export(args.run_id)}")
    elif args.command == "import":
        print(f"Imported human scores for {import_scores(args.run_id)} answers")
    else:
        report(args.run_id)


if __name__ == "__main__":
    main()
