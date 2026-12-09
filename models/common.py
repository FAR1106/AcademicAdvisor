"""Shared inference plumbing for the four architectures: request/response types and
streaming generation through Ollama with per-stage timing."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator, Protocol

import httpx

from shared.config import get_settings
from shared.response_processing import ThinkFilter, check_answer, clean_answer
from shared.utilities import StageTimer


class CatalogAccess(Protocol):
    """Read access to one institution's published catalog (implemented by the backend)."""

    def known_keys(self) -> set[str]: ...

    def documents_for(self, keys: list[str]) -> list[dict]: ...


@dataclass
class AdapterInfo:
    adapter_id: int
    version_number: int
    ollama_model_name: str
    trained_dataset_version_id: int | None


@dataclass
class AdvisorRequest:
    question: str
    institution_id: int
    institution_name: str
    history: list[dict] = field(default_factory=list)  # [{"role": "user"|"assistant", "content": str}]
    dataset_version_id: int | None = None
    dataset_version_number: int | None = None
    adapter: AdapterInfo | None = None
    top_k: int | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    context_length: int | None = None
    seed: int | None = None


def trimmed_history(history: list[dict]) -> list[dict]:
    """Recent turns only, each capped in length, to keep the prompt short."""
    limit = get_settings().max_history_messages
    recent = [m for m in history if m.get("role") in ("user", "assistant") and m.get("content")][-limit:]
    return [{"role": m["role"], "content": m["content"][:1200]} for m in recent]


_clients: dict[int, httpx.AsyncClient] = {}


def _async_client() -> httpx.AsyncClient:
    loop_id = id(asyncio.get_running_loop())
    client = _clients.get(loop_id)
    if client is None or client.is_closed:
        s = get_settings()
        client = httpx.AsyncClient(base_url=s.ollama_base_url, timeout=httpx.Timeout(s.inference_timeout_seconds, connect=5))
        _clients[loop_id] = client
    return client


def generation_options(req: AdvisorRequest) -> dict:
    s = get_settings()
    opts = {
        "temperature": s.llm_temperature if req.temperature is None else req.temperature,
        "repeat_penalty": s.llm_repeat_penalty,
        "top_p": 0.95,
        "top_k": 20,
        "num_predict": req.max_tokens or s.max_generation_tokens,
        "num_ctx": req.context_length or s.context_length,
    }
    if req.seed is not None:
        opts["seed"] = req.seed
    return opts


async def stream_generation(model: str, messages: list[dict], req: AdvisorRequest, timer: StageTimer,
                            base_event: dict) -> AsyncIterator[dict]:
    """Stream one chat completion. Yields 'thinking', 'token' and finally 'done' or 'error' events.

    Exactly one request is sent to Ollama per call. Reasoning text is never forwarded;
    only a 'thinking' signal is, so the interface can show that the model is working.
    """
    s = get_settings()
    payload = {"model": model, "messages": messages, "stream": True, "think": True,
               "keep_alive": s.ollama_keep_alive, "options": generation_options(req)}
    think_filter = ThinkFilter()
    parts: list[str] = []
    raw_parts: list[str] = []  # unfiltered content; the final answer is cleaned from this
    stats: dict = {}
    done_reason = None
    first_activity = ttft = None
    thinking_signalled = False
    sent_at = timer.elapsed_ms()
    try:
        async with _async_client().stream("POST", "/api/chat", json=payload) as resp:
            if resp.status_code != 200:
                body = (await resp.aread()).decode("utf-8", "replace")[:300]
                raise RuntimeError(f"Ollama returned HTTP {resp.status_code}: {body}")
            async for line in resp.aiter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise RuntimeError(str(chunk["error"]))
                msg = chunk.get("message") or {}
                if msg.get("thinking"):
                    if first_activity is None:
                        first_activity = timer.elapsed_ms()
                    if not thinking_signalled:
                        thinking_signalled = True
                        yield {"type": "thinking"}
                if msg.get("content"):
                    if first_activity is None:
                        first_activity = timer.elapsed_ms()
                    raw_parts.append(msg["content"])
                    visible = think_filter.feed(msg["content"])
                    if visible:
                        if ttft is None:
                            ttft = timer.elapsed_ms()
                        parts.append(visible)
                        yield {"type": "token", "text": visible}
                if chunk.get("done"):
                    stats = chunk
                    done_reason = chunk.get("done_reason")
        tail = think_filter.flush()
        if tail:
            if ttft is None:
                ttft = timer.elapsed_ms()
            parts.append(tail)
            yield {"type": "token", "text": tail}
    except (httpx.HTTPError, RuntimeError, json.JSONDecodeError) as exc:
        message = "The model took too long to respond." if isinstance(exc, httpx.TimeoutException) else f"Generation failed: {exc}"
        if isinstance(exc, httpx.ConnectError):
            message = "Cannot reach the Ollama service. Check that Ollama is running."
        yield {**base_event, "type": "error", "message": message, "timings": finalize_timings(timer, stats, sent_at, first_activity, ttft)}
        return

    # Cleaned from the raw text, not the streamed text: a stray </think> late in the stream means
    # everything before it was reasoning, which streaming could not know in advance.
    answer = clean_answer("".join(raw_parts))
    usable, error, warnings = check_answer(answer, done_reason)
    timings = finalize_timings(timer, stats, sent_at, first_activity, ttft)
    if not usable:
        yield {**base_event, "type": "error", "message": error, "timings": timings}
        return
    yield {**base_event, "type": "done", "answer": answer, "timings": timings, "warnings": warnings, "done_reason": done_reason}


def finalize_timings(timer: StageTimer, stats: dict, sent_at: float, first_activity: float | None, ttft: float | None) -> dict:
    ns = lambda key: round((stats.get(key) or 0) / 1e6, 2)  # noqa: E731
    out_tokens = stats.get("eval_count") or 0
    gen_ms = ns("eval_duration")
    total = timer.elapsed_ms()
    return {
        **timer.stages,
        "model_load_ms": ns("load_duration"),
        "prompt_eval_ms": ns("prompt_eval_duration"),
        "generation_ms": gen_ms,
        "first_activity_ms": first_activity,
        "ttft_ms": ttft,  # request arrival -> first visible answer token
        "thinking_ms": round(ttft - first_activity, 2) if ttft is not None and first_activity is not None else None,
        "request_sent_ms": sent_at,
        "total_ms": total,
        "prompt_tokens": stats.get("prompt_eval_count"),
        "output_tokens": out_tokens,
        "tokens_per_second": round(out_tokens / (gen_ms / 1000), 2) if gen_ms else None,
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


async def ollama_status() -> dict:
    """Service reachability, installed models and what is loaded (with CPU/GPU placement)."""
    try:
        client = _async_client()
        tags = (await client.get("/api/tags", timeout=5)).json().get("models", [])
        ps = (await client.get("/api/ps", timeout=5)).json().get("models", [])
        version = (await client.get("/api/version", timeout=5)).json().get("version")
    except Exception as exc:
        return {"reachable": False, "error": str(exc)[:200], "models": [], "loaded": []}
    loaded = []
    for m in ps:
        size, vram = m.get("size") or 0, m.get("size_vram") or 0
        loaded.append({"name": m.get("name"), "size_bytes": size, "gpu_fraction": round(vram / size, 2) if size else None,
                       "context_length": m.get("context_length"), "expires_at": m.get("expires_at")})
    return {"reachable": True, "version": version, "models": [m.get("name") for m in tags], "loaded": loaded}


def model_installed(installed: list[str], name: str) -> bool:
    return name in installed or f"{name}:latest" in installed or any(i.split(":")[0] == name for i in installed if ":" not in name)


def ollama_status_from_thread() -> dict:
    """ollama_status() for synchronous endpoints, which FastAPI runs in its worker threads.

    Endpoints that also do database or vector-store work must be plain `def`: work done inside an `async def`
    endpoint runs on the event loop and holds up every other request (sign-in, refresh) until it finishes.
    """
    import anyio.from_thread

    return anyio.from_thread.run(ollama_status)
