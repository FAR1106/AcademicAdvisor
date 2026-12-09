# Checks every external dependency AcademicAdvisor needs. Changes nothing.
# Usage: .\scripts\check_environment.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$failed = 0
function Report($name, $ok, $detail) {
    $mark = if ($ok) { '[ OK ]' } else { '[FAIL]'; $script:failed++ }
    Write-Host ("{0} {1,-22} {2}" -f $mark, $name, $detail) -ForegroundColor $(if ($ok) { 'Green' } else { 'Red' })
}
function Version($cmd, $arg) { try { (& $cmd $arg 2>&1 | Select-Object -First 1).ToString().Trim() } catch { $null } }

function OrElse($value, $fallback) { if ($value) { $value } else { $fallback } }
$py = Version 'python' '--version';  Report 'Python' ($py -match '3\.(1[0-2])') (OrElse $py 'not found (install 3.10-3.12)')
$node = Version 'node' '--version';  Report 'Node.js' ([bool]$node) (OrElse $node 'not found (install Node.js LTS)')
$npm = Version 'npm.cmd' '--version'; Report 'npm' ([bool]$npm) (OrElse $npm 'not found')
$git = Version 'git' '--version';    Report 'Git' ([bool]$git) (OrElse $git 'not found')

$mysql = Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue | Select-Object -First 1
Report 'MySQL service' ($mysql -and $mysql.Status -eq 'Running') $(if ($mysql) { "$($mysql.Name): $($mysql.Status)" } else { 'no MySQL service found' })
$port = Test-NetConnection -ComputerName 127.0.0.1 -Port 3306 -InformationLevel Quiet -WarningAction SilentlyContinue
Report 'MySQL port 3306' $port $(if ($port) { 'listening' } else { 'not listening' })

try {
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5
    $names = $tags.models.name
    Report 'Ollama' $true 'running on 127.0.0.1:11434 (not starting a second server)'
    foreach ($m in @('qwen3:4b', 'nomic-embed-text')) {
        $has = $names | Where-Object { $_ -eq $m -or $_ -eq "$m`:latest" }
        Report "  model $m" ([bool]$has) $(if ($has) { 'installed' } else { "missing - run: ollama pull $m" })
    }
    $ps = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 5
    foreach ($l in $ps.models) { Write-Host ("       loaded: {0} ({1:P0} on GPU)" -f $l.name, ($l.size_vram / [math]::Max($l.size, 1))) }
} catch {
    Report 'Ollama' $false 'not reachable - start the Ollama app (or run: ollama serve)'
}

Report '.env' (Test-Path '.env') $(if (Test-Path '.env') { 'present' } else { 'missing - copy .env.example to .env and fill it in' })
if (Test-Path '.env') {
    $envText = Get-Content '.env' -Raw
    Report '  DB_PASSWORD set' ($envText -match '(?m)^DB_PASSWORD=[^\r\n]+') 'required for MySQL'
    Report '  JWT_SECRET set' ($envText -match '(?m)^JWT_SECRET=[^\r\n]{32,}') 'at least 32 characters'
}
Report 'Python venv' (Test-Path '.venv\Scripts\python.exe') $(if (Test-Path '.venv') { '.venv' } else { 'missing - run .\scripts\setup.ps1' })
Report 'Frontend packages' (Test-Path 'frontend\node_modules') $(if (Test-Path 'frontend\node_modules') { 'installed' } else { 'missing - run .\scripts\setup.ps1' })

if (Test-Path '.venv\Scripts\python.exe') {
    Write-Host "`nPyTorch / LoRA hardware:" -ForegroundColor Cyan
    & .\.venv\Scripts\python.exe -m models.lora.hardware --summary
    Write-Host "`nApplication connectivity:" -ForegroundColor Cyan
    & .\.venv\Scripts\python.exe scripts\manage.py check
    if ($LASTEXITCODE) { $failed++ }
}
Write-Host ''
if ($failed) { Write-Host "$failed check(s) failed." -ForegroundColor Red; exit 1 } else { Write-Host 'All checks passed.' -ForegroundColor Green }
