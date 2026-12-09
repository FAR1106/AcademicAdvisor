# One-time setup: Python venv + dependencies, frontend packages, .env, database migrations.
# Usage: .\scripts\setup.ps1            (core)
#        .\scripts\setup.ps1 -WithLora  (also installs PyTorch + PEFT for LoRA training)
param([switch]$WithLora)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path '.venv')) {
    Write-Host 'Creating virtual environment (.venv)' -ForegroundColor Cyan
    py -3.10 -m venv .venv 2>$null; if (-not (Test-Path '.venv')) { python -m venv .venv }
}
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --upgrade pip
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw 'pip install failed' }

if ($WithLora) {
    # Intel Arc / Intel GPU: XPU build of PyTorch. Falls back to the CPU build if it cannot be installed.
    & $python -m pip install torch --index-url https://download.pytorch.org/whl/xpu
    if ($LASTEXITCODE) { & $python -m pip install torch --index-url https://download.pytorch.org/whl/cpu }
    & $python -m pip install -r requirements-lora.txt
    & $python -m models.lora.hardware
}

Push-Location frontend
npm install
if ($LASTEXITCODE) { Pop-Location; throw 'npm install failed' }
Pop-Location

if (-not (Test-Path '.env')) {
    Copy-Item .env.example .env
    $secret = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
    (Get-Content .env) -replace '^JWT_SECRET=$', "JWT_SECRET=$secret" | Set-Content .env -Encoding utf8
    Write-Host 'Created .env with a random JWT secret. Set DB_PASSWORD and SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD in it, then run this script again.' -ForegroundColor Yellow
    exit 0
}

Write-Host 'Applying database migrations' -ForegroundColor Cyan
& $python scripts\manage.py init-db
if ($LASTEXITCODE) { throw 'Database initialisation failed. Check DB_* settings in .env and that MySQL is running.' }
Write-Host "`nSetup complete. Start the app with .\scripts\start_backend.ps1 and .\scripts\start_frontend.ps1" -ForegroundColor Green
