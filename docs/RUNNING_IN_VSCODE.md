# Running AcademicAdvisor in VS Code (Windows)

## 1. Prerequisites (install once)

| Software | Version | Check in a terminal |
|---|---|---|
| Python | 3.10 - 3.12 (tested 3.10.11) | `py -3.10 --version` |
| Node.js LTS (includes npm) | 20 or newer (tested 24.19) | `node --version` and `npm --version` |
| Git | any recent | `git --version` |
| MySQL Server | 8.0 or newer, running as a Windows service | `Get-Service MySQL*` (status Running) |
| Ollama | 0.4 or newer | `ollama --version` |
| VS Code | recent | - |

VS Code extensions (VS Code offers them when you open the folder): Python, Python Debugger, ESLint, Tailwind CSS IntelliSense.

Ollama models (about 2.8 GB, once):

```powershell
ollama pull qwen3:4b
ollama pull nomic-embed-text
```

You also need the MySQL password of the account the app will use (e.g. `root`).

## 2. Open the project

`File > Open Folder...` and choose the `AcademicAdvisor` folder. Open a terminal with `` Ctrl+` `` (PowerShell).
If PowerShell refuses to run scripts, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 3. First-time setup

```powershell
.\scripts\setup.ps1 -WithLora
```

(`-WithLora` also installs PyTorch and PEFT for adapter training; leave it out for a lighter install.)
The first run creates `.env` and stops. Open `.env` and set at least:

```
DB_USER=root
DB_PASSWORD=<your MySQL password>
SUPERADMIN_EMAIL=<your email for the platform admin account>
SUPERADMIN_PASSWORD=<a strong password>
```

Then run the same command again: it installs everything, creates the `academicadvisor` database and applies the
migrations. Afterwards select the interpreter if VS Code asks: `Ctrl+Shift+P > Python: Select Interpreter > .venv`.

Optional demonstration data (UIUC public catalog; indexing takes a few minutes):

```powershell
.\.venv\Scripts\python.exe scripts\manage.py seed-demo
.\.venv\Scripts\python.exe scripts\manage.py setup-demo
```

Check everything:

```powershell
.\scripts\check_environment.ps1
```

## 4. Run the app every day

**Easiest:** `Ctrl+Shift+B` runs the *Start AcademicAdvisor* task, which opens the backend and frontend in two terminals.

**Or in two terminals yourself:**

Terminal 1 (backend):
```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn backend.main:app --reload --port 8000
```

Terminal 2 (frontend):
```powershell
cd frontend
npm run dev
```

Then open:

| What | URL |
|---|---|
| Web app | http://localhost:5173 |
| API docs | http://127.0.0.1:8000/docs |
| Health check | http://127.0.0.1:8000/health |

Ollama must be running (it starts with Windows after installation; `ollama list` checks it). Do not start a second
`ollama serve` if it is already running.

Sign in as the platform admin with `SUPERADMIN_EMAIL` / `SUPERADMIN_PASSWORD`. Demo accounts (if set up and
`DEMO_ACCESS_ENABLED=true`) are at http://localhost:5173/demo.

**Email:** by default (`EMAIL_MODE=outbox`) verification codes, invitations and reset links are written to
`data\outbox\` instead of being sent. Open the newest `.eml` file there to read them, or configure `EMAIL_MODE=smtp`
and the `SMTP_*` settings in `.env`.

Stop the servers with `Ctrl+C` in each terminal (or the trash icon on the task terminals).

## 5. Tests and debugging

```powershell
.\.venv\Scripts\python.exe -m pytest      # backend (uses a separate test database, academicadvisor_test)
cd frontend; npm test; cd ..              # frontend
```

Or the *Run backend tests* / *Run frontend tests* tasks (`Ctrl+Shift+P > Tasks: Run Task`), or the Testing panel.
To debug the API, stop the backend task and press `F5` with *Debug backend (FastAPI)* selected.

## 6. Common problems

| Symptom | Fix |
|---|---|
| `Access denied for user 'root'` | wrong `DB_USER` / `DB_PASSWORD` in `.env` |
| `Unknown database` or missing tables | `.\.venv\Scripts\python.exe scripts\manage.py init-db` |
| Chat says Ollama is not reachable | start the Ollama app; `ollama list` should answer |
| `model 'qwen3:4b' not found` | `ollama pull qwen3:4b` and `ollama pull nomic-embed-text` |
| Port 8000 or 5173 already in use | another copy is running; stop it or close its terminal |
| `npm` not recognised | reinstall Node.js LTS and reopen VS Code |
| After pulling new code | `.\.venv\Scripts\python.exe scripts\manage.py init-db` applies new migrations; `cd frontend; npm install` |
