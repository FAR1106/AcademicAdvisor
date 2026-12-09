"""Builds the comparison table and charts from a saved benchmark run.

    python -m evaluation.compare_models                      # latest run in results/raw
    python -m evaluation.compare_models results/raw/benchmark_run_3.json

Outputs results/processed/comparison_summary.json and HTML charts in results/charts/.
Charts are drawn only from recorded results. An architecture that did not run is
labelled PENDING and gets no bar.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evaluation import metrics
from shared.config import ARCHITECTURE_LABELS, ARCHITECTURES, RESULTS_DIR

GREEN, EMERALD, GREY, STEEL, AMBER, RED = "#39E58C", "#20C979", "#A3B0AD", "#778581", "#F2B84B", "#F07878"
BG, CARD, TEXT, GRID = "#171B1D", "#202729", "#F2F5F3", "#394448"


def latest_run_file() -> Path:
    files = sorted((RESULTS_DIR / "raw").glob("benchmark_run_*.json"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise SystemExit("No benchmark results found in results/raw. Run: python -m evaluation.benchmark --institution-id <id>")
    return files[-1]


def build_table(summary: dict) -> list[dict]:
    rows = []
    for arch in ARCHITECTURES:
        s = summary.get(arch, {"status": "PENDING"})
        row = {"architecture": arch, "label": ARCHITECTURE_LABELS[arch], "status": s["status"]}
        if s["status"] == "COMPLETED":
            a, lat, cost, human = s["automated"], s["latency"], s["cost"], s["human"]
            row.update({
                "answered": s["answered"], "errors": s["errors"],
                "correctness_automated": a["correctness"], "hallucination_rate_automated": a["hallucination_rate"],
                "abstention_rate": a["abstention_rate"], "relevance": a["relevance"], "context_faithfulness": a["context_faithfulness"],
                "retrieval_precision": a["retrieval_precision"], "retrieval_recall": a["retrieval_recall"],
                "mean_latency_s": round(lat["mean_total_ms"] / 1000, 2) if lat["mean_total_ms"] else None,
                "median_latency_s": round(lat["median_total_ms"] / 1000, 2) if lat["median_total_ms"] else None,
                "p95_latency_s": round(lat["p95_total_ms"] / 1000, 2) if lat["p95_total_ms"] else None,
                "mean_ttft_s": round(lat["mean_ttft_ms"] / 1000, 2) if lat["mean_ttft_ms"] else None,
                "mean_output_tokens": cost["mean_output_tokens"], "tokens_per_second": cost["mean_tokens_per_second"],
                "mean_cpu_percent": cost["mean_cpu_percent"], "mean_gpu_percent": cost["mean_gpu_percent"],
                "human_reviewed": human["reviewed"], "correctness_human": human["correctness"],
                "hallucination_rate_human": human["hallucination_rate"]})
        else:
            row["reason"] = s.get("reason")
        rows.append(row)
    return rows


def _bar(fig, row, col, table, key, title, colour, fmt=".2f"):
    import plotly.graph_objects as go

    done = [r for r in table if r["status"] == "COMPLETED" and r.get(key) is not None]
    pending = [r["label"] for r in table if r["status"] != "COMPLETED" or r.get(key) is None]
    fig.add_trace(go.Bar(x=[r["label"] for r in done], y=[r[key] for r in done], marker_color=colour, name=title,
                         text=[format(r[key], fmt) for r in done], textposition="outside", showlegend=False), row=row, col=col)
    for label in pending:
        fig.add_trace(go.Bar(x=[label], y=[0], showlegend=False, marker_color=STEEL, text=["PENDING" if key not in (
            "context_faithfulness", "retrieval_precision", "retrieval_recall") else "n/a"], textposition="outside"), row=row, col=col)


def build_charts(table: list[dict], summary: dict, title: str) -> dict[str, Path]:
    from plotly.subplots import make_subplots

    charts_dir = RESULTS_DIR / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    layout = dict(paper_bgcolor=BG, plot_bgcolor=CARD, font=dict(color=TEXT, family="Inter, sans-serif"), margin=dict(t=90, l=50, r=30, b=50))
    out: dict[str, Path] = {}

    fig = make_subplots(rows=2, cols=3, subplot_titles=["Correctness (automated)", "Hallucination rate (automated)", "Answer relevance",
                                                        "Context faithfulness", "Retrieval precision", "Retrieval recall"])
    for i, (key, colour) in enumerate([("correctness_automated", GREEN), ("hallucination_rate_automated", RED), ("relevance", GREY),
                                       ("context_faithfulness", EMERALD), ("retrieval_precision", GREY), ("retrieval_recall", GREY)]):
        _bar(fig, i // 3 + 1, i % 3 + 1, table, key, key, colour)
    fig.update_yaxes(range=[0, 1.15], gridcolor=GRID)
    fig.update_layout(title=f"Quality metrics - {title}", height=720, **layout)
    out["quality"] = charts_dir / "quality_metrics.html"
    fig.write_html(str(out["quality"]), include_plotlyjs="cdn")

    fig = make_subplots(rows=1, cols=3, subplot_titles=["Mean total latency (s)", "Mean time to first answer token (s)", "Output tokens per answer"])
    _bar(fig, 1, 1, table, "mean_latency_s", "latency", GREEN, ".1f")
    _bar(fig, 1, 2, table, "mean_ttft_s", "ttft", EMERALD, ".1f")
    _bar(fig, 1, 3, table, "mean_output_tokens", "tokens", GREY, ".0f")
    fig.update_yaxes(gridcolor=GRID)
    fig.update_layout(title=f"Latency and generation cost - {title}", height=460, **layout)
    out["latency"] = charts_dir / "latency_comparison.html"
    fig.write_html(str(out["latency"]), include_plotlyjs="cdn")

    import plotly.graph_objects as go

    fig = go.Figure()
    stages = [("mean_embedding_ms", "Embedding", GREY), ("mean_retrieval_ms", "Vector search", STEEL), ("mean_database_ms", "Database", AMBER),
              ("mean_prompt_eval_ms", "Prompt evaluation", EMERALD), ("mean_generation_ms", "Generation (reasoning + answer)", GREEN)]
    done = [a for a in ARCHITECTURES if summary.get(a, {}).get("status") == "COMPLETED"]
    for key, label, colour in stages:
        fig.add_trace(go.Bar(name=label, x=[ARCHITECTURE_LABELS[a] for a in done],
                             y=[(summary[a]["latency"].get(key) or 0) / 1000 for a in done], marker_color=colour))
    fig.update_layout(barmode="stack", title=f"Where the time goes (mean seconds per stage) - {title}", height=460,
                      yaxis=dict(gridcolor=GRID, title="seconds"), **layout)
    out["stages"] = charts_dir / "latency_stages.html"
    fig.write_html(str(out["stages"]), include_plotlyjs="cdn")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare architectures from a saved benchmark run")
    parser.add_argument("run_file", nargs="?")
    args = parser.parse_args()
    path = Path(args.run_file) if args.run_file else latest_run_file()
    run = json.loads(path.read_text(encoding="utf-8"))
    summary = metrics.summarise(run["results"], run["architectures"])
    for arch, stored in run.get("summary", {}).items():
        if stored.get("status") == "PENDING":
            summary[arch] = stored
    table = build_table(summary)
    title = f"run {run['run_id']}, {run.get('institution', '')}, {run['question_count']} questions"
    processed = RESULTS_DIR / "processed"
    processed.mkdir(parents=True, exist_ok=True)
    out = processed / "comparison_summary.json"
    out.write_text(json.dumps({"source": path.name, "run_id": run["run_id"], "institution": run.get("institution"),
                               "dataset_version_number": run.get("dataset_version_number"),
                               "adapter_version_number": run.get("adapter_version_number"), "question_count": run["question_count"],
                               "note": "Automated metrics are heuristic; human-reviewed scores are reported separately and only where a review exists.",
                               "table": table, "summary": summary}, indent=2), encoding="utf-8")
    charts = build_charts(table, summary, title)
    print(f"{'Architecture':13} {'Status':10} {'Correct':>8} {'Halluc.':>8} {'Latency s':>10} {'TTFT s':>8}")
    for r in table:
        if r["status"] == "COMPLETED":
            print(f"{r['label']:13} {r['status']:10} {r['correctness_automated']:>8} {r['hallucination_rate_automated']:>8} "
                  f"{r['mean_latency_s']:>10} {r['mean_ttft_s']:>8}")
        else:
            print(f"{r['label']:13} {r['status']:10} {r.get('reason') or ''}")
    print(f"\nSummary: {out}\nCharts: " + ", ".join(str(p) for p in charts.values()))


if __name__ == "__main__":
    main()
