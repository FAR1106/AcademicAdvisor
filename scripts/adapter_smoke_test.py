"""Checks a merged LoRA model in Ollama against the base model on courses it was trained on.

Uses benchmark-style wording (not a training template) and compares the course codes each model
names with the prerequisites in the training manifest's source data. No database needed.

    python scripts/adapter_smoke_test.py models/lora/adapters/uiuc-catalog-2019fa/training_manifest.json --n 4
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from models import registry  # noqa: E402
from models.common import AdapterInfo, AdvisorRequest  # noqa: E402
from shared.config import BASE_DIR  # noqa: E402
from shared.dataset_loader import load_table  # noqa: E402
from shared.preprocessing import normalise_dataset  # noqa: E402
from shared.utilities import code_key, find_course_codes  # noqa: E402


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("manifest")
    p.add_argument("--n", type=int, default=4)
    a = p.parse_args()
    m = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    path = BASE_DIR / "data" / "raw" / m["source_file"]
    df, _, _ = load_table(path.name, path.read_bytes())
    records, _ = normalise_dataset(df, m["mapping"])
    by_key = {r.code_key: r for r in records}
    trained = [by_key[code_key(c)] for c in m["training_courses"] if by_key[code_key(c)].items("prerequisite")]
    sample = random.Random(1).sample(trained, a.n)
    adapter = AdapterInfo(0, 0, m["ollama_model_name"], None)
    out = []
    for rec in sample:
        gold = {i.code_key for i in rec.items("prerequisite")}
        q = f"What are the prerequisites for {rec.course_code}?"
        row = {"course": rec.course_code, "gold": sorted(i.course_code for i in rec.items("prerequisite"))}
        for arch in ("prompt_only", "lora"):
            req = AdvisorRequest(question=q, institution_id=0, institution_name=m["institution_name"], adapter=adapter, seed=11)
            ev = await registry.collect(arch, req)
            ans = ev.get("answer", "")
            found = {code_key(c) for c in find_course_codes(ans)} - {rec.code_key}
            row[arch] = {"ok": ev["type"] == "done", "hits": len(found & gold), "extra": len(found - gold),
                         "total_s": round((ev.get("timings", {}).get("total_ms") or 0) / 1000, 1),
                         "ttft_s": round((ev.get("timings", {}).get("ttft_ms") or 0) / 1000, 1), "answer": ans[:220]}
        out.append(row)
        print(json.dumps(row, indent=1), flush=True)
    for arch in ("prompt_only", "lora"):
        hits = sum(r[arch]["hits"] for r in out)
        gold = sum(len(r["gold"]) for r in out)
        extra = sum(r[arch]["extra"] for r in out)
        print(f"{arch:12} correct prerequisite codes {hits}/{gold}, codes not in the gold list {extra}")


asyncio.run(main())
