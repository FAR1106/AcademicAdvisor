"""Latency and resource profiling.

ResourceSampler records CPU, RAM, Ollama process memory and (where Windows exposes it)
GPU utilisation while a request runs. Run as a script to profile cold-start and
warm-start latency of each architecture with a per-stage breakdown:

    python -m evaluation.latency_profiler --institution-id 1 --repeats 3
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from shared.config import ARCHITECTURES, RESULTS_DIR, get_settings

STAGES = ["queue_ms", "preprocessing_ms", "embedding_ms", "retrieval_ms", "database_ms", "prompt_ms", "model_load_ms",
          "prompt_eval_ms", "first_activity_ms", "thinking_ms", "ttft_ms", "generation_ms", "total_ms"]


class GpuSampler:
    """System-wide GPU utilisation from Windows performance counters (best effort).

    Windows reports utilisation per process and engine. The busiest engine type is used
    as the GPU figure, which is how Task Manager derives its headline number.
    If the counters are unavailable the sampler reports None rather than a guess.
    """

    _LINE_RE = re.compile(r"engtype_(\w+?)\s*\)?\\utilization percentage\s*:\s*([\d.,]+)", re.I)

    def __init__(self) -> None:
        self.samples: list[float] = []
        self.available = False
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        command = ("Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -Continuous -SampleInterval 1 -ErrorAction SilentlyContinue | "
                   "ForEach-Object { $g = @{}; foreach ($s in $_.CounterSamples) { if ($s.InstanceName -match 'engtype_(\\w+)') "
                   "{ $g[$Matches[1]] += $s.CookedValue } }; ($g.Values | Measure-Object -Maximum).Maximum }")
        try:
            self._proc = subprocess.Popen(["powershell", "-NoProfile", "-Command", command], stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            return
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            try:
                self.samples.append(min(float(line.strip().replace(",", ".")), 100.0))
                self.available = True
            except ValueError:
                continue

    def mark(self) -> int:
        return len(self.samples)

    def since(self, mark: int) -> list[float]:
        return self.samples[mark:]

    def stop(self) -> None:
        if self._proc is not None:
            self._proc.kill()


class ResourceSampler:
    """Samples CPU / RAM / Ollama memory in a background thread between start() and stop()."""

    def __init__(self, gpu: GpuSampler | None = None, interval: float = 0.5) -> None:
        self.gpu = gpu
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.cpu: list[float] = []
        self.ram: list[float] = []
        self.ollama_rss: list[float] = []
        self._gpu_mark = 0

    @staticmethod
    def _ollama_processes() -> list[psutil.Process]:
        procs = []
        for p in psutil.process_iter(["name"]):
            try:
                if "ollama" in (p.info["name"] or "").lower() or "llama" in (p.info["name"] or "").lower():
                    procs.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return procs

    def start(self) -> None:
        self._gpu_mark = self.gpu.mark() if self.gpu else 0
        psutil.cpu_percent(interval=None)
        procs = self._ollama_processes()

        def loop() -> None:
            while not self._stop.wait(self.interval):
                self.cpu.append(psutil.cpu_percent(interval=None))
                self.ram.append(psutil.virtual_memory().used / 1e9)
                rss = 0.0
                for p in procs:
                    try:
                        rss += p.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                self.ollama_rss.append(rss / 1e9)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self) -> dict:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        gpu = self.gpu.since(self._gpu_mark) if self.gpu and self.gpu.available else []
        mean = lambda xs: round(statistics.fmean(xs), 2) if xs else None  # noqa: E731
        return {"cpu_percent_mean": mean(self.cpu), "cpu_percent_max": round(max(self.cpu), 2) if self.cpu else None,
                "ram_used_gb_mean": mean(self.ram), "ollama_rss_gb_mean": mean(self.ollama_rss),
                "gpu_percent_mean": mean(gpu), "gpu_percent_max": round(max(gpu), 2) if gpu else None,
                "gpu_measured": bool(gpu), "samples": len(self.cpu)}


def unload_model(model: str) -> None:
    """Ask Ollama to unload a model so the next request is a true cold start."""
    import httpx

    try:
        httpx.post(f"{get_settings().ollama_base_url}/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)
    except httpx.HTTPError:
        pass


async def profile(institution_id: int, question: str, repeats: int, architectures: list[str]) -> dict:
    from backend.app.catalog.service import PublishedCatalog
    from backend.app.database.connection import session_scope
    from backend.app.database.models import Institution
    from backend.app.models import service as model_service
    from models import registry

    gpu = GpuSampler()
    gpu.start()
    report: dict = {"question": question, "repeats": repeats, "architectures": {}}
    try:
        for arch in architectures:
            with session_scope() as db:
                inst = db.get(Institution, institution_id)
                req = model_service.build_request(db, inst, question, [], seed=11)
            if arch in registry.USES_ADAPTER and req.adapter is None:
                report["architectures"][arch] = {"status": "PENDING", "reason": "no trained adapter"}
                continue
            if arch in registry.USES_RETRIEVAL and req.dataset_version_id is None:
                report["architectures"][arch] = {"status": "PENDING", "reason": "no published dataset"}
                continue
            catalog = PublishedCatalog(institution_id, req.dataset_version_id) if arch in registry.USES_RETRIEVAL else None
            model = req.adapter.ollama_model_name if arch in registry.USES_ADAPTER else get_settings().base_model_name
            unload_model(model)
            await asyncio.sleep(2)
            runs = []
            for i in range(repeats + 1):
                sampler = ResourceSampler(gpu)
                sampler.start()
                final = await registry.collect(arch, req, catalog)
                resources = sampler.stop()
                runs.append({"kind": "cold" if i == 0 else "warm", "ok": final["type"] == "done", "error": final.get("message"),
                             "timings": final.get("timings", {}), "resources": resources})
                t = final.get("timings", {})
                print(f"[{arch}] {'cold' if i == 0 else 'warm'} total={t.get('total_ms')} ttft={t.get('ttft_ms')} load={t.get('model_load_ms')}", flush=True)
            warm = [r["timings"] for r in runs[1:] if r["ok"]]
            report["architectures"][arch] = {
                "status": "COMPLETED", "model": model, "cold": runs[0],
                "warm_mean": {s: round(statistics.fmean([w[s] for w in warm if w.get(s) is not None]), 2)
                              for s in STAGES if any(w.get(s) is not None for w in warm)},
                "warm_runs": runs[1:]}
    finally:
        gpu.stop()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Cold/warm latency profile of each architecture")
    parser.add_argument("--institution-id", type=int, required=True)
    parser.add_argument("--question", default="What are the prerequisites for CS 225?")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--architectures", default=",".join(ARCHITECTURES))
    args = parser.parse_args()
    report = asyncio.run(profile(args.institution_id, args.question, args.repeats, args.architectures.split(",")))
    out = RESULTS_DIR / "processed" / f"latency_profile_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
