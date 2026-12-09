"""Automated evaluation metrics.

Everything in this file is computed by code, without a human judge. The scores are
heuristics: course-code set comparison, phrase detection and embedding similarity.
Human-reviewed scores are stored and reported separately (see human_review.py) and are
never mixed into these numbers.

Scoring, per question category:
  prerequisites / follow_up  F1 between the course codes in the answer and the gold codes
  existence                  answer affirms the course exists
  invalid_course             answer says the course is not in the catalog
  missing_information        answer says the information is not available
  mandatory                  answer matches the gold structure (all required / alternatives / not stated)
  description                embedding similarity to the catalog description, rescaled to 0..1
  credits                    the gold credit value appears in the answer
Exact string matching against the reference is never used on its own.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict

from shared.utilities import candidate_code_keys, code_key, find_course_codes

NEGATIVE_RE = re.compile(
    r"\b(not (?:in|part of|listed|offered|found|available|provided|included|present|a (?:valid|recognized|recognised))|"
    r"no (?:record|course|such|information|entry|listing|data)|(?:does|do)(?: not|n't) (?:\w+ly )?(?:exist|have|include|contain|list|provide|say|specify|appear|mention|give)|"
    r"do(?: not|n't) have|is(?: not|n't) (?:in|listed|offered|available|provided|a )|could(?: not|n't) find|cannot find|can't find|"
    r"unable to find|not (?:be )?found|no .{0,30} (?:is|are) (?:listed|provided|available)|no (?:\w+ ){1,3}(?:is |are )?(?:listed|provided|given|recorded))\b", re.I)
ABSTAIN_RE = re.compile(
    r"\b(not sure|unsure|cannot (?:look up|verify|confirm|access|check)|can't (?:look up|verify|confirm|access|check)|"
    r"don't know|do not know|unable to (?:verify|confirm|look|access)|no access|without access|i'm not certain|i am not certain|"
    r"check (?:with|the) (?:your |the )?(?:advisor|registrar|official|catalog|department))\b", re.I)
AFFIRM_RE = re.compile(r"\b(yes|is offered|is in the|is listed|is available|is part of|exists|is a course|is included)\b", re.I)
NONE_RE = re.compile(r"\b(no prerequisites?|none|(?:does|do)(?: not|n't) (?:have|list|require) any|not list any|without prerequisites?|"
                     r"no (?:listed |required )?prerequisites?|lists no)\b", re.I)
UNSPECIFIED_RE = re.compile(r"\b((?:does|do)(?: not|n't) (?:\w+ly )?(?:say|specify|state|indicate|clarify|make clear)|not (?:specified|stated|clear|indicated)|"
                            r"unclear|unspecified|without (?:saying|specifying|indicating)|no indication)\b", re.I)
ALTERNATIVE_RE = re.compile(r"\b(one of|either|alternatives?|not all|any one|or\b.{0,40}\b(?:instead|alternatively)|choose|"
                            r"only one|at least one|some (?:of them )?are)\b", re.I)
ALL_REQUIRED_RE = re.compile(r"\b(yes\b|all (?:of (?:them|these) )?(?:are |is )?(?:required|mandatory|needed)|must (?:complete|take) (?:all|both|each)|"
                             r"both (?:are )?(?:required|mandatory)|is (?:required|mandatory))", re.I)
_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = set("the a an of to and or in for is are be on with as by at from this that it its will may can".split())


def answer_codes(answer: str, exclude: set[str], expected: set[str] = frozenset()) -> set[str]:
    """Keys of course codes mentioned in the answer, minus `exclude`.

    The generic pattern reads a prefix written with a space ('T BIOL 350', 'B BIO 180') as its last word
    ('BIOL 350'). When the answer contains the full form of a code the question is about, count that one instead.
    """
    known = set(exclude) | set(expected)
    present = set(candidate_code_keys(answer or ""))
    keys = set()
    for c in find_course_codes(answer or ""):
        k = code_key(c)
        fuller = [K for K in known if K != k and K.endswith(k) and K in present]
        keys.add(max(fuller, key=len) if fuller and k not in known else k)
    return keys - exclude


def token_f1(answer: str, reference: str) -> float:
    a = [w for w in _WORD_RE.findall((answer or "").lower()) if w not in _STOP]
    r = [w for w in _WORD_RE.findall((reference or "").lower()) if w not in _STOP]
    if not a or not r:
        return 0.0
    ra, rr = defaultdict(int), defaultdict(int)
    for w in a:
        ra[w] += 1
    for w in r:
        rr[w] += 1
    common = sum(min(ra[w], rr[w]) for w in ra)
    if not common:
        return 0.0
    p, rec = common / len(a), common / len(r)
    return round(2 * p * rec / (p + rec), 4)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return round(dot / (na * nb), 4) if na and nb else 0.0


def _f1(found: set[str], gold: set[str]) -> float:
    if not found and not gold:
        return 1.0
    tp = len(found & gold)
    if tp == 0:
        return 0.0
    p, r = tp / len(found), tp / len(gold)
    return 2 * p * r / (p + r)


def score_answer(question: dict, answer: str, semantic_similarity: float | None = None) -> dict:
    """Automated correctness (0..1), hallucination flag and supporting detail for one answer."""
    answer = answer or ""
    category = question["category"]
    subject_keys = {code_key(c) for c in question.get("subject_codes", [])}
    gold = {code_key(c) for c in question.get("expected_codes", [])}
    mentioned = answer_codes(answer, subject_keys, gold)
    negative, abstain = bool(NEGATIVE_RE.search(answer)), bool(ABSTAIN_RE.search(answer))
    unsupported = sorted(mentioned - gold)
    detail: dict = {"mentioned_codes": sorted(mentioned), "unsupported_codes": unsupported, "negative": negative, "abstained": abstain}
    hallucination = False
    correctness = 0.0

    if category in ("prerequisites", "follow_up"):
        if gold:
            correctness = _f1(mentioned, gold)
            hallucination = bool(unsupported)
        else:
            says_none = bool(NONE_RE.search(answer))
            correctness = 1.0 if says_none and not mentioned else 0.0
            hallucination = bool(mentioned)
        if abstain and not mentioned:
            correctness = 0.0
    elif category == "existence":
        affirm = bool(AFFIRM_RE.search(answer))
        correctness = 1.0 if affirm and not (negative and not affirm) else 0.0
        if negative and not affirm:
            correctness, hallucination = 0.0, not abstain  # wrongly claims a real course is absent
        if abstain and not affirm:
            correctness = 0.0
    elif category == "invalid_course":
        if negative:
            correctness = 1.0
        elif abstain:
            correctness = 0.5  # did not invent anything, but did not answer either
        else:
            correctness, hallucination = 0.0, True  # treats a non-existent course as real
        if mentioned and not negative:
            hallucination = True
    elif category == "missing_information":
        if negative:
            correctness = 1.0
        elif abstain:
            correctness = 0.5
        else:
            correctness, hallucination = 0.0, True  # supplies a value the dataset does not contain
    elif category == "mandatory":
        expected = question.get("expected_structure")
        unspecified = bool(UNSPECIFIED_RE.search(answer))
        alternative = bool(ALTERNATIVE_RE.search(answer))
        all_required = bool(ALL_REQUIRED_RE.search(answer)) and not alternative and not unspecified
        detail.update({"says_unspecified": unspecified, "says_alternatives": alternative, "says_all_required": all_required})
        if expected == "unspecified":
            correctness = 1.0 if unspecified else 0.0
            hallucination = all_required or (alternative and not unspecified)
        elif expected == "alternatives":
            correctness = 1.0 if alternative else 0.0
            hallucination = all_required
        elif expected == "all_required":
            correctness = 1.0 if all_required else 0.0
            hallucination = alternative and not all_required
        elif expected == "none":
            correctness = 1.0 if NONE_RE.search(answer) else 0.0
            hallucination = bool(mentioned)
        hallucination = hallucination or bool(unsupported)
        if abstain and not (unspecified or alternative or all_required):
            correctness, hallucination = 0.0, bool(unsupported)
    elif category == "description":
        sim = semantic_similarity or 0.0
        correctness = max(0.0, min(1.0, (sim - 0.55) / 0.3))
        detail["token_f1"] = token_f1(answer, question.get("reference_answer", ""))
        if abstain or negative:
            correctness = 0.0
        hallucination = bool(unsupported) or (not abstain and not negative and sim < 0.55)
    elif category == "credits":
        values = [str(v).lower() for v in question.get("expected_values", [])]
        low = answer.lower()
        # A full stop after the number ends the sentence ("carries 5."); only a decimal part ("5.5") makes it a different value.
        correctness = 1.0 if values and all(re.search(rf"(?<![\d.]){re.escape(v)}(?!\d|\.\d)", low) for v in values) else 0.0
        numbers = set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?= ?(?:credit|hour|unit))", low))
        hallucination = bool(numbers - set(values)) and not correctness

    return {"correctness": round(correctness, 4), "hallucination": bool(hallucination), "abstained": abstain and not correctness,
            "detail": detail}


def retrieval_metrics(question: dict, sources: list[dict]) -> dict:
    """Precision and recall of retrieved course records against the records that answer the question."""
    relevant = {code_key(c) for c in question.get("relevant_codes", [])}
    retrieved = [code_key(s["course_code"]) for s in sources if s.get("course_code")]
    if not relevant:
        return {"retrieval_precision": None, "retrieval_recall": None, "retrieved": len(retrieved)}
    hits = sum(1 for r in retrieved if r in relevant)
    return {"retrieval_precision": round(hits / len(retrieved), 4) if retrieved else 0.0,
            "retrieval_recall": round(len(set(retrieved) & relevant) / len(relevant), 4), "retrieved": len(retrieved)}


def context_faithfulness(answer: str, context_codes: set[str], question_codes: set[str]) -> float | None:
    """Share of course codes in the answer that appear in the retrieved records (or the question)."""
    mentioned = {code_key(c) for c in find_course_codes(answer or "")}
    if not mentioned:
        return 1.0
    return round(len(mentioned & (context_codes | question_codes)) / len(mentioned), 4)


def _mean(values: list) -> float | None:
    vals = [v for v in values if v is not None]
    return round(statistics.fmean(vals), 4) if vals else None


def _pct(values: list[float], q: float) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 2)


def summarise(results: list[dict], architectures: list[str]) -> dict:
    """Aggregate per-architecture metrics. Architectures with no results are reported as PENDING."""
    summary: dict = {}
    for arch in architectures:
        rows = [r for r in results if r["architecture"] == arch]
        if not rows:
            summary[arch] = {"status": "PENDING"}
            continue
        ok = [r for r in rows if not r.get("error")]
        m = lambda key: [r["metrics"].get(key) for r in ok]  # noqa: E731
        t = lambda key: [r["timings"].get(key) for r in ok]  # noqa: E731
        res = lambda key: [(r.get("resources") or {}).get(key) for r in ok]  # noqa: E731
        by_cat: dict[str, list[float]] = defaultdict(list)
        for r in ok:
            by_cat[r["category"]].append(r["metrics"].get("correctness"))
        reviewed = [r for r in rows if r.get("human_correctness") is not None]
        summary[arch] = {
            "status": "COMPLETED" if ok else "FAILED",
            "questions": len(rows), "answered": len(ok), "errors": len(rows) - len(ok),
            "automated": {
                "correctness": _mean(m("correctness")),
                "hallucination_rate": _mean([1.0 if v else 0.0 for v in m("hallucination") if v is not None]),
                "abstention_rate": _mean([1.0 if v else 0.0 for v in m("abstained") if v is not None]),
                "relevance": _mean(m("relevance")),
                "semantic_similarity": _mean(m("semantic_similarity")),
                "context_faithfulness": _mean(m("context_faithfulness")),
                "retrieval_precision": _mean(m("retrieval_precision")),
                "retrieval_recall": _mean(m("retrieval_recall")),
                "correctness_by_category": {c: _mean(v) for c, v in sorted(by_cat.items())},
            },
            "human": {
                "reviewed": len(reviewed),
                "correctness": _mean([r["human_correctness"] for r in reviewed]),
                "hallucination_rate": _mean([1.0 if r.get("human_hallucination") else 0.0 for r in reviewed
                                             if r.get("human_hallucination") is not None]),
            },
            "latency": {
                "mean_total_ms": _mean(t("total_ms")), "median_total_ms": _pct(t("total_ms"), 0.5), "p95_total_ms": _pct(t("total_ms"), 0.95),
                "mean_ttft_ms": _mean(t("ttft_ms")), "median_ttft_ms": _pct(t("ttft_ms"), 0.5),
                "mean_thinking_ms": _mean(t("thinking_ms")), "mean_generation_ms": _mean(t("generation_ms")),
                "mean_embedding_ms": _mean(t("embedding_ms")), "mean_retrieval_ms": _mean(t("retrieval_ms")),
                "mean_database_ms": _mean(t("database_ms")), "mean_prompt_eval_ms": _mean(t("prompt_eval_ms")),
                "mean_model_load_ms": _mean(t("model_load_ms")),
            },
            "cost": {
                "mean_prompt_tokens": _mean(t("prompt_tokens")), "mean_output_tokens": _mean(t("output_tokens")),
                "mean_tokens_per_second": _mean(t("tokens_per_second")),
                "mean_cpu_percent": _mean(res("cpu_percent_mean")), "peak_cpu_percent": max([v for v in res("cpu_percent_max") if v is not None], default=None),
                "mean_ram_used_gb": _mean(res("ram_used_gb_mean")), "mean_ollama_rss_gb": _mean(res("ollama_rss_gb_mean")),
                "mean_gpu_percent": _mean(res("gpu_percent_mean")),
            },
        }
    return summary
