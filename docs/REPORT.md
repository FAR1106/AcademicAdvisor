# AcademicAdvisor - build report

Date: 2026-11-14. Machine: Windows 11, Intel Core Ultra 7 255H, 32 GB RAM, Intel Arc 140T, Python 3.10.11,
Node 24.19.0, MySQL 26.7 (service `MySQL267`), Ollama 0.40.8.

Everything below is either **executed and observed** or explicitly marked **PENDING**. No metric in this
report was estimated.

## Status

All phases have been executed. MySQL was configured on 2026-11-14 (root account, local server), migrations
0001 and 0002 are applied, the demo college is seeded and indexed, the LoRA adapter is trained, merged and
registered, the four-architecture benchmark has run in full, and the authentication/onboarding system has been
tested through the API and in the browser. Remaining limitations are listed at the end.

## Environment inspection (Phase 1) - done

| Check | Result |
|---|---|
| Python | 3.10.11 (venv `.venv`) |
| CPU | Intel Core Ultra 7 255H, 16 threads, AMD64 |
| GPU | Intel Arc 140T (16 GB shared), driver 32.0.101.9150 |
| CUDA | not available (no NVIDIA GPU) - no CUDA packages installed |
| PyTorch | `2.14.1+xpu`; `torch.xpu.is_available() == True`; bf16 verified on device |
| Matmul 2048^2 x10 | XPU bf16 0.072 s, XPU fp32 0.56 s, CPU fp32 5.15 s |
| Ollama | 0.40.8, `qwen3:4b` (Q4_K_M, 4.0B) loaded **100% GPU**, `nomic-embed-text` installed |
| LoRA feasibility | measured: 2.0 s/step mean on XPU bf16 (10-step probe, ~180-token sequences) -> feasible on the GPU |

## Dependencies installed

Python (`requirements.txt`): fastapi 0.162, uvicorn, sqlalchemy 2, pymysql, cryptography, alembic, pydantic 2,
pydantic-settings, email-validator, python-multipart, PyJWT, bcrypt, pandas, numpy, openpyxl, xlrd, xlwt, pypdf,
chromadb, ollama, httpx, psutil, scikit-learn, plotly, python-dotenv, pytest, pytest-asyncio, pytest-cov.
LoRA (`requirements-lora.txt`): torch 2.14.1+xpu, transformers 5.20.2, peft 0.21.3, accelerate 1.15.0,
datasets 5.2.0, sentencepiece, safetensors, gguf 0.19.0.
Frontend: react 19, react-router-dom 7, @tanstack/react-query 5, axios, react-hook-form, zod 4, recharts 3,
lucide-react, tailwindcss 4, vite 7, typescript 5.6, eslint 9, vitest 3, @testing-library/*.
(`socket.io-client` not installed: streaming uses fetch + NDJSON, so it is not needed. passlib replaced by
bcrypt directly; python-jose replaced by the maintained PyJWT.)

## Tests executed

| Suite | Command | Result |
|---|---|---|
| Backend unit (ingestion, parsing, metrics, answer cleaning, security, training/benchmark separation) | `pytest tests/datasets tests/models tests/backend` | 38 passed |
| Integration: platform (roles, tenant isolation, invalid tokens, suspension, upload rejection, upload -> index -> publish -> rollback across two colleges, embedding reuse, grounded RAG chat, cross-college chat access, unavailable architecture) | `pytest tests/integration/test_platform.py` | passed |
| Integration: authentication acceptance criteria 1-16, plus password policy, student ID, rejected application, refresh-token reuse, code attempt limit, rate limiting, role injection, demo disabled | `pytest tests/integration/test_auth.py` | passed |
| **Total backend** | `python -m pytest` (real MySQL test database, real Ollama) | **67 passed, 0 failed** |
| Frontend (stream parser, architecture cards, chat error/sources, safe Markdown, password policy, password toggle, code entry) | `npm test` | **16 passed** |
| Frontend type-check / lint / build | `tsc -b`, `eslint .`, `vite build` | pass / 0 errors (1 fast-refresh warning) / pass |

Defects found by tests and fixed: reasoning text could survive a stray `</think>` in the final answer; the email
outbox crashed for paths outside the project and did not sort messages in send order; the student dashboard showed
stale conversation counts; the environment check reported an empty `DB_PASSWORD` as set.

## Live checks executed

- Backend starts; `/docs` 200; protected endpoints return 401 without a token; `/health` reports
  `database: false, ollama: true, base_model: true, embedding_model: true`.
- `nomic-embed-text` embeddings: 768 dimensions. ChromaDB persistent client opens.
- Dataset inspection of the two UIUC files (no code changes, auto-detected mapping):
  - `uiuc-prerequisites.csv`: 8,589 courses, 0 rejected; numbered columns detected as one-prerequisite-per-column;
    4,298 requisite links stored as `unspecified` (the file does not state AND/OR), 75 codes not in the catalog,
    28 rows whose declared count differs, 13 self-references removed.
  - `uiuc-catalog-2019-fa.csv`: 8,589 courses; Subject + Number combined into codes; prerequisites read from
    "Prerequisite:" sentences for 2,983 courses (1,404 alternative / 2,970 required / 871 unspecified links).
    Example: CS 225 -> "one of CS 125, ECE 220; and one of CS 173, MATH 213".

## Early latency check (single Prompt-Only request)

Prompt-Only, one warm request, "What does a prerequisite mean?": TTFT 21.99 s, total 26.56 s, 381 output tokens
at 15.1 tokens/s, of which 20.67 s was hidden reasoning before the first answer token; model load 19 ms (warm);
prompt evaluation 319 ms.

**Bottleneck:** the Thinking-2507 model always reasons first, and reasoning tokens are generated at the same
~15 tokens/s as answer tokens. Shorter prompts and retrieval do not remove this; the only large levers are fewer
reasoning tokens (a non-thinking Qwen3-4B build, e.g. Instruct-2507, which would change the research baseline)
or faster token generation. All four architectures share this cost.

The full four-architecture measurements are in the benchmark section below.

## LoRA training - done (real run)

Command: `python -m models.lora.train --from-file data/raw/uiuc-catalog-2019-fa.csv --subjects CS,MATH,ECE,STAT,PHYS
--max-courses 200 --epochs 2 --rank 32 --learning-rate 3e-4` (log: `results/raw/lora_training_uiuc-catalog-2019fa.log`,
manifest: `models/lora/adapters/uiuc-catalog-2019fa/training_manifest.json`).

| Item | Value |
|---|---|
| Base weights | `Qwen/Qwen3-4B-Thinking-2507` (matches Ollama `qwen3:4b`), frozen (asserted) |
| Device / precision | Intel Arc XPU, bf16 (LoRA matrices fp32) |
| LoRA | rank 32, alpha 64, q/k/v/o of layers 24-35; 7,864,320 trainable of 4,030,332,416 (0.195%) |
| Data | 200 courses, 562 train / 62 validation examples |
| Validation loss | 3.1078 before -> 0.2910 (epoch 1) -> **0.2763** (epoch 2) |
| Training time | 14.5 min (+30 s model load) |
| Merge | 48 tensors merged into a copy of the Ollama GGUF (Q8_0), registered as `academicadvisor-lora-uiuc-catalog-2019fa` in 57.5 s |

An earlier 4-epoch attempt stopped without an error after epoch 3 (validation loss 0.2955, 0.2689, 0.2739;
log kept as `lora_training_uiuc-catalog-2019fa.interrupted-4epoch.log`). Validation loss had stopped improving
after epoch 2, so the final run uses 2 epochs.

## Spot check: four architectures on trained courses (not the benchmark)

`scripts/adapter_smoke_test.py` and `scripts/grounding_smoke_test.py`, 4 courses sampled (seed 1) from the
adapter's training courses, question "What are the prerequisites for X?" (benchmark wording, not a training
template), 9 gold prerequisite codes in total. RAG/Hybrid here use **exact course-code lookup only** from an
in-memory catalog (semantic search disabled, no database). n=4 is far too small for conclusions; this only shows
the pipelines work end to end with the model.

| Architecture | Correct codes | Codes not in the catalog answer | Mean TTFT | Mean total |
|---|---|---|---|---|
| Prompt-Only | 1/9 | 0 (mostly declines to answer) | 22-54 s | 33-60 s |
| PEFT-LoRA | **0/9** | **13** | ~3 s | 4-8 s |
| RAG | 9/9 | 0 | 44.7 s | 47.1 s |
| Hybrid | 9/9 | 0 | **4.3 s** | **6.4 s** |

Observations, to be confirmed by the full benchmark:
- The adapter learned the answer format and a short reasoning style (reasoning dropped from ~20-90 s to ~2-5 s),
  but **did not memorise the facts** even for courses it was trained on, and it now answers confidently with
  invented codes. Low validation loss here mostly reflects the formulaic template text, not fact recall.
  More examples per course and more epochs might change this; it was not tried.
- Hybrid combines RAG's grounded answers with the adapter's short reasoning: same correctness as RAG on this
  sample, about 7x lower latency. This is the most promising latency improvement found so far.

## Four-architecture benchmark - done (run 2)

Command: `python -m evaluation.benchmark --institution-id 1 --questions evaluation/benchmark_questions.json`.
Raw results: `results/raw/benchmark_run_2.json`. Summary: `results/processed/comparison_summary.json`.
Charts: `results/charts/quality_metrics.html`, `latency_comparison.html`, `latency_stages.html`.

24 questions generated from the published UIUC catalog (dataset v2), 3 per category, identical for all four
architectures; seed 2026, temperature 0.6, max 1,536 generated tokens, context 4,096, top-k 4; one warm-up request
per architecture before timing; 96 answers, 0 errors, 27.7 minutes. 12 of the 24 benchmark courses were in the
adapter's training set (benchmark wording differs from training wording).

| Architecture | Correctness (auto) | Hallucination (auto) | Abstained | Mean latency | Median | p95 | Mean TTFT | Output tokens |
|---|---|---|---|---|---|---|---|---|
| Prompt-Only | 0.21 | 0.13 | 0.67 | 28.5 s | 28.1 s | 40.9 s | 22.3 s | 525 |
| RAG | **0.92** | **0.04** | 0.00 | 22.9 s | 20.4 s | 41.0 s | 20.7 s | 432 |
| PEFT-LoRA | 0.33 | 0.67 | 0.00 | **2.4 s** | 2.5 s | 3.3 s | **1.2 s** | 47 |
| Hybrid | 0.83 | 0.08 | 0.00 | 5.4 s | 5.2 s | 8.9 s | 3.9 s | 54 |

Correctness by category (automated):

| Category | Prompt-Only | RAG | PEFT-LoRA | Hybrid |
|---|---|---|---|---|
| prerequisites | 0.00 | 0.67 | 0.13 | 0.67 |
| existence | 0.00 | 1.00 | 1.00 | 1.00 |
| invalid course | 0.83 | 1.00 | 0.00 | 1.00 |
| missing information | 0.50 | 1.00 | 0.00 | 0.67 |
| are prerequisites mandatory | 0.00 | 0.67 | 0.67 | 0.33 |
| description | 0.00 | 1.00 | 0.49 | 1.00 |
| credits | 0.33 | 1.00 | 0.33 | 1.00 |
| follow-up | 0.00 | 1.00 | 0.00 | 1.00 |

Retrieval (RAG and Hybrid identical): recall 1.00 (the record that answers the question was always retrieved,
through exact course-code lookup), precision 0.20 (1 relevant record among the ~5 returned), context faithfulness
1.00 (no course code in an answer that was not in the retrieved records). Retrieval stages for RAG: embedding 37 ms,
vector search 67 ms, MySQL 2 ms per question. Hybrid's embedding time is ~0 ms because the same questions were
already in the query-embedding cache from the RAG pass.

Where the time goes: for Prompt-Only and RAG, hidden reasoning before the first answer token takes 22.0 s and
18.3 s on average, 77-80% of the total. The fine-tuned adapter learned to reason briefly (0.9-1.2 s), which is why
LoRA and Hybrid are 5-10x faster. Generation speed is the same for all four (19-22 tokens/s, all 100% on the Arc
GPU per `ollama ps`). Mean CPU during a request: 22% / 15% / 7% / 13%. GPU utilisation from Windows counters was
96% / 89% for Prompt-Only / RAG; the 5-6% recorded for LoRA / Hybrid is **not reliable**: the counter sampler reads
once per second with start-up lag and misses most of a 2-5 s request.

Interpretation (automated metrics, n=24, single run; treat as indicative):
- Retrieval is what makes answers correct: RAG and Hybrid 0.92 / 0.83 versus 0.21 / 0.33 without retrieval.
- The adapter alone hallucinates the most (0.67): it answers confidently, invents prerequisites, and calls
  non-existent courses real (invalid course 0.00). Fine-tuning taught format and brevity, not facts.
- Hybrid keeps most of RAG's accuracy at about a quarter of RAG's latency. It lost on "are all prerequisites
  mandatory" (0.33) and one "missing information" question, where RAG's longer reasoning helped.
- Prompt-Only mostly declines to answer (abstained 0.67), so its hallucination rate is low but it is rarely useful.
- Human review: none recorded yet (`python -m evaluation.human_review export --run-id 2`, or the Evaluation page).

Run 1 (stopped by the user after 39 answers) is kept in the database, marked cancelled, and excluded from these numbers.

## Authentication and onboarding - done

Implemented and tested: student sign-up with college-specific email domains (one college per domain; public
providers refused), optional student ID, 6-digit email verification (keyed hash stored, 15-minute expiry,
5 attempts); college-admin applications reviewed and approved or rejected by the super admin (nothing created before
approval; duplicate colleges, domains and admin emails refused); three sign-in forms whose choice is only checked
against the server-side role; 15-minute access tokens bound to a server-side session plus rotating 7-day refresh
tokens in httpOnly SameSite=Strict cookies with reuse detection; immediate sign-out; password reset by single-use
30-minute link that signs out all sessions; rate limits; audit-log entries for sign-in, failures, registrations,
approvals, resets and demo sessions; Quick Demo Access for all three roles, restricted to the demo college, with
reset to a recorded baseline.

Verified in the browser against the running app (main database): landing-page navigation and sections; sign-in
portals and Quick Demo Access (all three roles enabled); demo student session with the demo banner; session restored
after a full page reload; sign-out ends the session (a protected page then redirects to sign-in); the demo super admin
sees only the demo college on all seven platform pages; a new college applied through the form (weak password refused,
strength meter shown), verified its email from the outbox, was refused sign-in while pending, was approved by the
real super admin on the Applications page, and its admin then signed in (after being refused on the Student form
with a "switch" link) to their own empty college dashboard; a student registered for that college (gmail and
wrong-domain addresses refused), verified, and reached their dashboard; forgot password, emailed link, new
password, old password refused, new password accepted.

New tables (migration 0002): `college_email_domains`, `student_profiles`, `college_admin_profiles`,
`college_registration_requests`, `email_verification_tokens`, `password_reset_tokens`, `user_sessions`,
`refresh_tokens`; new columns `institutions.is_demo`, `institutions.website`, `users.email_verified_at`,
`users.is_demo`. The existing `institutions` table was kept rather than renamed to `colleges`, and super-admin
endpoints live under `/api/platform/...` because `/api/admin/...` already belongs to college admins.

## Remaining limitations

- **Email is not delivered.** `EMAIL_MODE=outbox` writes verification codes and reset links to `data/outbox/`.
  Configure `EMAIL_MODE=smtp` and the `SMTP_*` settings before real users rely on it.
- Rate limiting is in-memory per process; a multi-process deployment needs a shared store.
- No optional second factor for super admins.
- `COOKIE_SECURE=false` for local HTTP; set it to `true` behind HTTPS.
- The demo college is the UIUC demonstration data on `illinois.edu`; a real UIUC student who registers there is
  flagged as a demo account and removed by "Reset demo data".
- Benchmark metrics are automated heuristics on 24 questions from one run; no human review yet; GPU utilisation for
  sub-5-second requests is not measured reliably.
- The LoRA adapter does not memorise catalog facts; PEFT-LoRA alone should not be used for answers students rely on.
- Indexing dataset version 1 took 2.95 h because the machine slept during it; version 2 (same size) took 6.2 min.

## Chat latency improvements (2026-11-17, measured)

Methods: (1) preload the chat and embedding models when the backend starts and keep them loaded for 2 hours
(`PRELOAD_MODELS=true`, `OLLAMA_KEEP_ALIVE=2h`); (2) make Hybrid the default architecture for the UIUC demo college
(admins can change it under Models), chosen because the benchmark measured it at 0.83 correctness vs 0.92 for RAG at
about a quarter of the latency. Architectures and prompts used in the research comparison were not changed.

| Measurement (UIUC college, same machine) | Before | After |
|---|---|---|
| First question after models were unloaded | 35.9 s (RAG, old default) / 10.0 s (Hybrid, cold) | 5.0 s (models preloaded) |
| Typical answer | ~31 s (RAG warm, CS 225 prerequisites, 3 runs) | 5.6 s mean / 5.0 s median (5 student questions, client-side, Hybrid) |

Sources: `results/processed/latency_profile_20261117_203852.json` (before), `scripts/student_latency_check.py` (after).
RAG itself is unchanged (~31 s warm): its cost is the base model's hidden reasoning (~29 s), which this model build
cannot switch off.

Also fixed: 681 UIUC course records contained HTML entities (e.g. "Algorithms &amp; Models"); dataset cleaning and
answer cleaning now decode them, and `scripts/fix_html_entities.py` repaired the stored records and re-embedded the
681 affected documents.

## Second dataset: University of Washington (2026-11-19/20, measured)

To check that the results are not specific to UIUC, the UW course catalog (16,893 courses from three campuses;
columns Campus, Department, Code, Name, Credits, Areas of Knowledge, Prerequisites, Offered; no descriptions) was
loaded as its own college (id 5) with `python scripts/manage.py seed-college`, indexed (10 min) and benchmarked with
the same seed and 3 questions per category. UW has no description column, so it has 21 questions instead of 24.
Prompt-Only and RAG ran first (run 3); a UW adapter was then trained with the UIUC adapter's settings and PEFT-LoRA
and Hybrid ran on the same 21 questions (run 4, `evaluation/benchmark_questions_uw.json`).

UW adapter (`uw-catalog`, adapter v1 of college 5): 200 courses from CSE, MATH, E E, STAT, PHYS (the UW counterparts
of UIUC's CS, MATH, ECE, STAT, PHYS), 562 train / 62 validation examples, rank 32, 2 epochs, learning rate 3e-4,
Arc GPU bf16. Training 11.9 min (UIUC 14.5 min); validation loss 3.26 -> 0.157 (UIUC 3.11 -> 0.276). The GGUF merge
logged 8.4 h against 1 min for UIUC; the machine was most likely asleep during it.

Import changes needed for this catalog: the subject prefix is in `Department` and the number in `Code`, and
prefixes contain spaces or symbols (`E E`, `B BIO`, `CS&SS`). The importer now detects this layout and matches
requisites against the dataset's own prefixes (so `B BIO 180` is not read as Seattle's `BIO 180`), and LoRA training
selects subjects and builds non-existent course codes by the full prefix.

| Architecture | UW correctness | UIUC correctness | UW hallucination | UIUC hallucination | UW mean latency | UIUC mean latency |
|---|---|---|---|---|---|---|
| Prompt-Only | 0.29 | 0.21 | 0.19 | 0.13 | 32.7 s | 28.5 s |
| RAG | 1.00 | 0.92 | 0.00 | 0.04 | 29.3 s | 22.9 s |
| PEFT-LoRA | 0.38 | 0.33 | 0.62 | 0.67 | 4.2 s | 2.4 s |
| Hybrid | 0.90 | 0.83 | 0.10 | 0.08 | 5.1 s | 5.4 s |

The UIUC findings hold on a second, differently structured catalog: retrieval is what makes answers correct, the
adapter alone answers confidently and invents (it said the non-existent TPSYCH 736, SWED 530 and TCOM 660 are real,
and gave departments the catalog does not have), and Hybrid keeps most of RAG's accuracy at about a sixth of its
latency. Hybrid's UW errors: CSE 377 given instead of CEE 377, and TCOM 660 called a real course.

Scorer corrections, applied to all three runs with `python -m evaluation.rescore` (previous files kept as
`results/raw/benchmark_run_<id>.before-rescore.json`): the automated scorer did not recognise "the records **do** not
provide", "do not **explicitly** state", "no department listed", a credit value at the end of a sentence
("carries 5."), or a prefix written with a space in an answer ("T BIOL 350" was read as "BIOL 350"). No UIUC verdict
changed. UW: four RAG verdicts (0.85 -> 1.00) and five LoRA/Hybrid verdicts (LoRA 0.33 -> 0.38, Hybrid 0.71 -> 0.90).

Caveats: 21 automated verdicts per architecture and no human review. One RAG follow-up answer (T BIOL 350) listed the
right prerequisites but added that "both are required", which the catalog does not say; the follow-up scorer checks
codes only. UW Prompt-Only/RAG latencies were measured while the backend was restarted on the same machine and are
not directly comparable with UIUC's. Files: `results/raw/benchmark_run_3.json`, `benchmark_run_4.json`,
`benchmark_uw_runs_3_4.json`, `results/processed/comparison_summary_uw.json`, `results/charts/*_uw.html`.
