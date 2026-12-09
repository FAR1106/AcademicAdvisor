"""RAG vs Hybrid on the same trained courses, using an in-memory catalog (exact course-code lookup).

Semantic search is disabled here (no database / vector index needed), so only the exact-match path
of retrieval is exercised. Not a substitute for the benchmark.

    python scripts/grounding_smoke_test.py models/lora/adapters/uiuc-catalog-2019fa/training_manifest.json --n 4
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
from shared import embedding_service  # noqa: E402
from shared.config import BASE_DIR  # noqa: E402
from shared.dataset_loader import load_table  # noqa: E402
from shared.preprocessing import build_document_text, normalise_dataset, required_by_index  # noqa: E402
from shared.utilities import code_key, find_course_codes  # noqa: E402


class MemoryCatalog:
    def __init__(self, records):
        index = required_by_index(records)
        self.docs = {r.code_key: {"course_code": r.course_code, "code_key": r.code_key, "title": r.course_title,
                                  "text": build_document_text(r, index.get(r.code_key, [])), "source_record": r.source_record} for r in records}

    def known_keys(self):
        return set(self.docs)

    def documents_for(self, keys):
        return [self.docs[k] for k in keys if k in self.docs]


def _no_search(*_a, **_k):
    raise RuntimeError("semantic search disabled in this smoke test")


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
    embedding_service.search = _no_search  # exact-match retrieval only
    catalog = MemoryCatalog(records)
    adapter = AdapterInfo(0, 0, m["ollama_model_name"], None)
    totals = {"rag": [0, 0, 0, []], "hybrid": [0, 0, 0, []]}
    for rec in sample:
        gold = {i.code_key for i in rec.items("prerequisite")}
        q = f"What are the prerequisites for {rec.course_code}?"
        for arch in ("rag", "hybrid"):
            req = AdvisorRequest(question=q, institution_id=0, institution_name=m["institution_name"], adapter=adapter,
                                 dataset_version_id=1, dataset_version_number=1, seed=11)
            ev = await registry.collect(arch, req, catalog)
            ans = ev.get("answer", "")
            found = {code_key(c) for c in find_course_codes(ans)} - {rec.code_key}
            t = totals[arch]
            t[0] += len(found & gold); t[1] += len(gold); t[2] += len(found - gold); t[3].append(ev.get("timings", {}))
            print(f"[{arch}] {rec.course_code} gold={sorted(i.course_code for i in rec.items('prerequisite'))} "
                  f"ttft={(ev.get('timings', {}).get('ttft_ms') or 0) / 1000:.1f}s total={(ev.get('timings', {}).get('total_ms') or 0) / 1000:.1f}s "
                  f"{ev['type']}: {ans[:200] or ev.get('message')}", flush=True)
    for arch, (hits, gold, extra, timings) in totals.items():
        mean = lambda k: sum((x.get(k) or 0) for x in timings) / len(timings) / 1000  # noqa: E731
        print(f"{arch:7} correct codes {hits}/{gold}, extra codes {extra}, mean TTFT {mean('ttft_ms'):.1f}s, mean total {mean('total_ms'):.1f}s")


asyncio.run(main())
