# AcademicAdvisor

Multi-college academic advising platform and a research harness that compares four ways of answering
academic questions with the same base model, **Qwen3:4B**:

| Architecture | What it does | Catalog access at answer time |
|---|---|---|
| Prompt-Only | Base model + system prompt (baseline) | none |
| RAG | Base model + retrieved catalog records (nomic-embed-text + ChromaDB + exact course-code lookup) | retrieval |
| PEFT-LoRA | Base model + LoRA adapter fine-tuned on the catalog (base weights frozen) | none |
| Hybrid | LoRA-adapted model + retrieved records; records win when they disagree | retrieval |

Colleges upload their own catalogs (CSV, XLSX, XLS, JSON, text PDFs) with whatever column names they
use. Columns are detected automatically, uncertain ones are shown to the administrator to confirm, and
every upload becomes a versioned, separately indexed dataset that can be published and rolled back.

---

## Stack

React 19 + Vite + TypeScript + Tailwind CSS 4 (frontend) - FastAPI + Uvicorn (API) - MySQL + SQLAlchemy 2 + Alembic -
ChromaDB - Ollama (`qwen3:4b`, `nomic-embed-text`) - Hugging Face Transformers + PEFT + PyTorch (LoRA training) -
Pandas / Pydantic (ingestion) - Recharts + Plotly (charts) - psutil (resource sampling) - PyJWT + bcrypt (auth) -
Pytest + Vitest/React Testing Library.

## Hardware notes (verified on the development machine)

- Windows 11, Intel Core Ultra 7 255H (16 threads), 32 GB RAM, Intel Arc 140T integrated GPU, Python 3.10.11.
- **No CUDA.** PyTorch is installed from the XPU index (`torch 2.14.1+xpu`); `torch.xpu.is_available()` is `True`
  and bf16 matmuls run on the Arc GPU (10 x 2048^2 matmul: 0.07 s on XPU bf16 vs 5.2 s on CPU fp32).
  `models/lora/hardware.py` probes this at run time and falls back to CPU fp32 when XPU is unavailable.
- **Ollama** reports `qwen3:4b` loaded 100% on GPU (Vulkan/Arc), Q4_K_M, ~15 tokens/s generation.
- The `qwen3:4b` tag is the **Thinking-2507** build: it always reasons before answering. Reasoning is requested
  separately (`think=True`), never shown, and any inline `<think>` text is stripped. Reasoning tokens are the
  main latency cost (see *Latency* below).
- Ollama 0.40.8 on Windows cannot load a LoRA adapter at run time, so the trained adapter is **merged into a copy
  of the base GGUF** (only the targeted attention tensors are rewritten, stored as Q8_0) and registered as its
  own Ollama model (`models/lora/gguf_merge.py`). All four architectures therefore run on the same runtime.

## Project layout

```
backend/            FastAPI app (auth, institutions, admin, datasets, catalog, chat, models, evaluation)
  app/database/     SQLAlchemy models, Alembic migrations
shared/             config, dataset loading + column detection, normalisation, embeddings/ChromaDB, answer cleaning
models/             the four architectures + LoRA training / GGUF merge
  prompt_only/ rag/ lora/ hybrid/   registry.py routes a request to one of them
evaluation/         benchmark.py, metrics.py, compare_models.py, human_review.py, latency_profiler.py, build_benchmark.py
frontend/           React app (src/pages: public, student, admin, platform, research)
scripts/            setup.ps1, check_environment.ps1, start_backend.ps1, start_frontend.ps1, manage.py
tests/              backend, datasets, models, integration (frontend tests: frontend/src/__tests__)
data/raw/           UIUC demo data (prerequisite list + 2019 Fall catalog)
results/            raw benchmark output, processed summaries, charts, training logs
```

## Setup (Windows PowerShell)

Step-by-step for VS Code, including prerequisites and daily commands: [docs/RUNNING_IN_VSCODE.md](docs/RUNNING_IN_VSCODE.md).

Requirements: Python 3.10-3.12, Node.js LTS, Git, MySQL Server 8+, Ollama.

```powershell
ollama pull qwen3:4b
ollama pull nomic-embed-text
```

```powershell
.\scripts\setup.ps1 -WithLora
```

The first run creates `.env` from `.env.example` with a random `JWT_SECRET` and stops. Fill in at least:

- `DB_PASSWORD` (and `DB_USER` if not `root`)
- `SUPERADMIN_EMAIL`, `SUPERADMIN_PASSWORD` - the first platform administrator

then run `.\scripts\setup.ps1` again: it creates the database and applies the Alembic migrations.
Manual equivalent:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install torch --index-url https://download.pytorch.org/whl/xpu   # or /whl/cpu
python -m pip install -r requirements-lora.txt
cd frontend; npm install; cd ..
python scripts\manage.py init-db
```

Check everything:

```powershell
.\scripts\check_environment.ps1
```

## Running

Terminal 1 (API, http://127.0.0.1:8000, docs at http://127.0.0.1:8000/docs):

```powershell
.\scripts\start_backend.ps1
```

Terminal 2 (web app, http://localhost:5173):

```powershell
.\scripts\start_frontend.ps1
```

The backend checks Ollama first and never starts a second server if one is running.

### Demo data

```powershell
python scripts\manage.py seed-demo
```

Creates the approved institution *University of Illinois Urbana-Champaign* (`illinois.edu`), a college admin and a
student (emails `DEMO_ADMIN_EMAIL` / `DEMO_STUDENT_EMAIL`, passwords `DEMO_ADMIN_PASSWORD` / `DEMO_STUDENT_PASSWORD`
from `.env`), then loads two dataset versions through the same service code the upload page uses:

1. `uiuc-prerequisites.csv` - course codes + numbered prerequisite columns only;
2. `uiuc-catalog-2019-fa.csv` - titles, descriptions, credits, terms; prerequisites parsed from the description text.

UIUC is only the demonstration dataset. Nothing in the code refers to it.

## Roles

| Role | Can |
|---|---|
| Platform super admin | review college applications, activate/suspend colleges, manage college admins, user overview, dataset/model status across colleges, activity log, demo environment |
| College admin | upload/map/validate/publish/roll back datasets, manage students, email domains, model settings, train adapters, run benchmarks |
| Student | chat, course explorer, prerequisite viewer, conversation history, profile |

## Sign-up, sign-in and sessions

- **Sign up** (`/signup`) offers two paths. There is no public super-admin registration; the first super admin comes
  from `SUPERADMIN_EMAIL` / `SUPERADMIN_PASSWORD` via `manage.py init-db`.
  - *Student*: choose the college, use an email at one of that college's domains (each college configures its own;
    a domain belongs to one college only; public providers such as gmail.com are refused), optional student ID if the
    college requires one, then confirm the email with a 6-digit code. The account is a student account, always.
  - *College admin*: an application (college details, domains, designation, verification notes). The email is
    verified with a code, then the application waits for a super admin. Nothing is created and no admin access
    exists until it is approved; duplicate colleges, domains and admin emails are refused.
- **Sign in** (`/signin`) has Student, College Admin and Super Admin forms. The form is only checked against the
  account's real role (a wrong form gets "use the X sign-in"); the role always comes from the database.
- **Sessions**: a 15-minute access token kept in memory plus a 7-day refresh token in an httpOnly, SameSite=Strict
  cookie. Each refresh rotates the token; reusing an already-rotated token revokes the session. Access tokens carry
  the session id and the server checks it on every request, so sign-out, deactivation and password resets take
  effect immediately. Reloading the page restores the session from the cookie.
- **Password reset** (`/forgot-password`): single-use link, 30-minute expiry, signs out every session. Responses do
  not reveal whether an account exists.
- **Rate limits** on sign-in, registration, verification, resend, password reset and demo access (in-memory,
  per process).
- **Email**: `EMAIL_MODE=smtp` sends through `SMTP_*`. The default `EMAIL_MODE=outbox` writes messages to
  `data/outbox/` instead, for development only; the UI says so when that happens. **Configure SMTP before real use.**

### Demonstration mode

The sign-in page has a **Quick demo sign-in** button under the form for the selected role: Student and College
Administrator enter the University of Illinois Urbana-Champaign demo college; Platform Super Admin enters a demo
platform account that sees only the demo college. `/demo` offers the same three accounts on one page. Both call
`POST /api/auth/demo-login`, which signs in the server's own demo account (no credentials in the frontend), and both
are hidden unless the server enables them:

```powershell
python scripts\manage.py seed-demo     # demo college with public UIUC catalog data (if not done already)
python scripts\manage.py setup-demo    # marks it as the demo college, flags demo accounts, records a reset baseline
```

plus `DEMO_ACCESS_ENABLED=true` in `.env`. Demo accounts can change only demo colleges; the demo super admin sees only
demo colleges and demo accounts and cannot approve applications or add colleges. *Platform > Demo environment >
Reset demo data* removes demo conversations and demo-created data; people who registered themselves are kept.

### College onboarding

- **Register Your College** (`/signup/college`): official name, type, website, country, address, contact person,
  designation, official email, password, permitted student domains, supporting information. The email is verified,
  the request becomes *Pending Approval* and every super admin is emailed. Approval creates the college and activates
  its first College Admin with the password they chose. A college registers once; duplicates are refused.
- **Added by the super admin** (College Management > Add college): active at once; the administrator gets an
  invitation link (7 days, single use) to choose their own password. More administrators can be invited per college.
- **College Management** (`/platform/colleges`): all colleges, pending/rejected applications, approved and suspended
  colleges, administrators (invite, resend, deactivate), registration date, last activity, dataset/index/adapter
  status and configuration (name, type, website, country, address, domains, student-ID requirement).

Every tenant query is filtered by the institution of the authenticated user, read from the database on each request
(not from the token), and each college has its own ChromaDB collection.

## Dataset pipeline

1. **Upload** - type, size (`MAX_UPLOAD_SIZE_MB`) and content signature are checked; files are stored under a
   server-generated name.
2. **Inspect** - columns are matched against known names and checked against their values (e.g. a column named
   "Course" holding only numbers is treated as a course number). Each suggestion has a confidence; anything
   below 0.9 is highlighted for the admin to confirm.
3. **Map** - the admin confirms or corrects every column (`course_code`, `course_title`, `description`,
   `prerequisites`, `corequisites`, `credits`, `department`, `academic_period`, one-per-column requisites,
   subject + number pairs, "keep as additional information", or "ignore").
4. **Validate** - normalised preview, rejected rows, identical and conflicting duplicates, missing values, fields
   the file does not provide, requisite codes not in the catalog.
5. **Create version** - records and requisites are stored in MySQL as a new draft version.
6. **Index** - one document per course is embedded with nomic-embed-text and stored in the college's collection
   tagged with the version id. Documents whose text is unchanged reuse the stored vector. The index is verified
   (count + self-retrieval probe); a failure removes the partial vectors and marks the version `failed`.
7. **Publish** - only a verified version can be published. The live pointer switches in one transaction; the
   previous version is archived and can be restored with one click.

**Prerequisite semantics are never invented.** "A and (B or C)" becomes a required item plus a one-of group.
A bare list of codes (UIUC's numbered columns, or "A, B" with no connective) is stored as `unspecified`, shown as
such in the viewer, and the model is told the dataset does not say whether all are required.

After a new version is published, an adapter trained on another version is marked **outdated** (RAG and Hybrid
switch to the new data immediately; PEFT-LoRA needs retraining).

## LoRA training

```powershell
# from the web app: Models > Train adapter (runs as a background process, progress tracked in MySQL)
# or from the command line on a catalog file:
python -m models.lora.train --from-file data\raw\uiuc-catalog-2019-fa.csv --institution-name "University of Illinois Urbana-Champaign" `
    --name uiuc-catalog-2019fa --subjects CS,MATH,ECE,STAT,PHYS --max-courses 200 --epochs 2 --rank 32 --learning-rate 3e-4
python scripts\manage.py register-adapter --manifest models\lora\adapters\uiuc-catalog-2019fa\training_manifest.json --institution-id 1
```

Training data is generated from the stored records only (prerequisites, descriptions, credits, titles, existence,
plus "course does not exist" negatives). Question wordings used for training and for the benchmark are disjoint
(enforced by a test). Base weights stay frozen (asserted), LoRA rank 32 on q/k/v/o of the last 12 layers,
bf16 on the Arc GPU, 90/10 train/validation split, a checkpoint per epoch, then merge + `ollama create`.

## Evaluation

```powershell
python -m evaluation.benchmark --institution-id 1 --per-category 3 --save-questions
python -m evaluation.compare_models                # summary JSON + Plotly charts in results\
python -m evaluation.latency_profiler --institution-id 1 --repeats 3   # cold vs warm, per stage
python -m evaluation.human_review export --run-id 1  # CSV for manual scoring; import / report afterwards
```

or *Evaluation > Run benchmark* in the web app. Benchmark questions and gold answers are generated from the
published dataset in 8 categories (prerequisites, existence, invalid course, missing information, are all
prerequisites mandatory, description, credits, two-turn follow-up). Every architecture gets identical questions,
seed and generation settings; a warm-up request precedes timing.

Automated metrics (heuristic, clearly labelled as such): correctness by category (course-code F1, negation /
abstention detection, embedding similarity for descriptions - never exact string match alone), hallucination,
relevance, context faithfulness, retrieval precision/recall, latency per stage, TTFT, tokens, CPU/RAM/GPU usage.
Human-reviewed correctness and hallucination are stored separately and reported in their own columns.
Architectures that could not run are reported as **PENDING**; no number is ever filled in for them.

## Tests

```powershell
python -m pytest                       # unit tests + integration tests (integration needs MySQL; uses DB_TEST_NAME)
cd frontend; npm test; npm run lint; npm run build
```

## Status

See [docs/REPORT.md](docs/REPORT.md) for what has been executed and measured, and what is still pending.

## Experimenting with a second dataset (e.g. University of Washington)

Every college has its own dataset versions, vector index, model settings, adapters and evaluation runs. To compare
results on another catalog, create another college; do not upload it into the UIUC college (publishing it there
would replace UIUC's live catalog for UIUC's students).

```powershell
python scripts/manage.py seed-college --name "University of Washington" --domain uw.edu --admin-email catalog.admin@uw.edu --admin-password "<choose one>" --files data/raw/uw-courses.csv
python -m evaluation.benchmark --institution-id <id printed above>
```

`data/raw/uw-courses.csv` is the UW catalog export (Campus, Department, Code, Name, Credits, Areas of Knowledge,
Prerequisites, Offered). The importer recognises `Department` as the subject prefix (including prefixes with spaces
or symbols such as `E E`, `B BIO`, `CS&SS`) and joins it with `Code`. It has no descriptions, so description
questions are answered as "not available". The same can be done in the UI: super admin → Colleges → Add college,
then that college's admin → Datasets → upload, review mapping, validate, publish.

## Updating a college's dataset (e.g. a modified UIUC catalog)

1. Edit a copy of the catalog file (keep the same columns). For the UIUC file, a course's prerequisites appear in
   **both** `Description` ("Prerequisite: ...") and `Section Info` for about 2,400 courses. Change both, otherwise
   the stored record contains the old and the new prerequisites and the models may answer with either.
   To remove a course, delete its row; other courses that still list it as a prerequisite are reported as
   "requisite codes that do not appear as courses".
2. College admin > Datasets > New upload > confirm mapping > Validate > Create version and build index.
   Unchanged courses reuse their vectors, so re-indexing a modified 8,589-course file takes well under a minute.
3. Publish it. RAG and Hybrid answer from the new version immediately. The LoRA adapter is marked **outdated**:
   PEFT-LoRA keeps answering from what it memorised and Hybrid may mix memorised facts with the records, which is
   exactly what the comparison measures; retrain (Models > Train adapter) for an adapter of the new version.
4. Benchmark: `python -m evaluation.benchmark --institution-id 1` generates questions from the published version.
5. Roll back at any time with Restore on an earlier version (the adapter becomes current again if it was trained on it).

Run command-line jobs that write the vector store (`seed-college`, `seed-demo`, re-indexing scripts) while
the backend is stopped, or use the web UI instead: Chroma's local store is not safe for two processes writing at once.
A version left in "Indexing" by a stopped or reloaded backend is resumed automatically when the backend starts.
