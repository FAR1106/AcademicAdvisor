# Starts the FastAPI backend on http://127.0.0.1:8000 (API docs at /docs).
# Checks Ollama first and never starts a second Ollama server.
param([switch]$NoReload)
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
try {
    Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 3 | Out-Null
} catch {
    $running = Get-Process -Name 'ollama*' -ErrorAction SilentlyContinue
    if ($running) { Write-Host 'Ollama is starting but not answering yet; continuing.' -ForegroundColor Yellow }
    else {
        Write-Host 'Ollama is not running. Starting it in the background.' -ForegroundColor Yellow
        Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
        Start-Sleep -Seconds 3
    }
}
$args = @('-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000')
if (-not $NoReload) { $args += @('--reload', '--reload-dir', 'backend', '--reload-dir', 'shared', '--reload-dir', 'models', '--reload-dir', 'evaluation') }
& .\.venv\Scripts\python.exe @args
