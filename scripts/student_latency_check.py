"""Times answers the way a student experiences them: demo student sign-in, then the chat API with the college's
default architecture, measured on the client (includes HTTP, retrieval, reasoning and streaming).

    python scripts/student_latency_check.py               # needs the backend on :8000 and DEMO_ACCESS_ENABLED=true
"""
from __future__ import annotations

import json
import statistics
import sys
import time

import httpx

API = "http://127.0.0.1:8000/api"
QUESTIONS = [
    "What are the prerequisites for CS 225?",
    "What is CS 374 about?",
    "How many credit hours is MATH 241?",
    "Is CS 999 offered?",
    "What do I need before ECE 391?",
]


def main() -> None:
    with httpx.Client(timeout=300) as client:
        r = client.post(f"{API}/auth/demo-login", json={"role": "student"})
        r.raise_for_status()
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        status = client.get(f"{API}/models/status", headers=headers).json()
        arch = sys.argv[1] if len(sys.argv) > 1 else status["default_architecture"]
        print(f"architecture: {arch}")
        loaded = [m["name"] for m in status["ollama"]["loaded"]]
        print(f"models already loaded: {loaded}")
        totals = []
        for q in QUESTIONS:
            started = time.perf_counter()
            first = None
            final = {}
            with client.stream("POST", f"{API}/chat/stream", headers=headers, json={"question": q, "architecture": arch}) as resp:
                for line in resp.iter_lines():
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if ev["type"] == "token" and first is None:
                        first = time.perf_counter() - started
                    if ev["type"] in ("done", "error"):
                        final = ev
            total = time.perf_counter() - started
            totals.append(total)
            answer = (final.get("answer") or final.get("message") or "").replace("\n", " ")
            print(f"{total:6.1f} s total | first words after {first or 0:5.1f} s | {q} -> {answer[:90]}")
        print(f"mean {statistics.fmean(totals):.1f} s, median {statistics.median(totals):.1f} s, first question {totals[0]:.1f} s")


if __name__ == "__main__":
    main()
