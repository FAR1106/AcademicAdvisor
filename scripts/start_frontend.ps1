# Starts the Vite dev server on http://localhost:5173 (API calls are proxied to port 8000).
$root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $root 'frontend')
if (-not (Test-Path 'node_modules')) { npm install }
npm run dev
