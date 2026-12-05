<#
.SYNOPSIS
    Sets up the backend as a uv project: backend\.venv, backend\uv.lock, all packages,
    and backend\.env from backend\.env.example.

.DESCRIPTION
    1. Checks that uv is installed (install once: winget install astral-sh.uv).
    2. Runs "uv sync" in backend\: uv gets Python 3.12 if needed (backend\.python-version),
       creates backend\.venv, writes backend\uv.lock the first time and installs exactly the
       versions in it, plus the dev tools (pytest, ruff).
    3. Creates backend\.env from backend\.env.example if it does not exist. A .env still in
       the project root (old layout) is moved into backend\ instead.

    Safe to run again at any time (for example after pulling changes to uv.lock).

.EXAMPLE
    scripts\setup.ps1
    scripts\setup.ps1 -NoDev      # server: leave out pytest and ruff
#>
[CmdletBinding()]
param([switch]$NoDev)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"

Write-Host "== Lead Qualification Agent: setup (uv) ==" -ForegroundColor Cyan

# 1. uv
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "[FAIL] uv is not installed. Install it once, then open a NEW PowerShell window:" -ForegroundColor Red
    Write-Host "       winget install astral-sh.uv"
    Write-Host "       (or: powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`")"
    exit 1
}
Write-Host "uv: $(uv --version)"

# 2. Old layout leftovers (root .venv / egg-info are no longer used)
foreach ($old in @(".venv", "lead_qualification_agent.egg-info", "backend\lead_qualification_agent.egg-info")) {
    if (Test-Path (Join-Path $Root $old)) {
        Write-Host "[INFO] $old is from the old setup and is no longer used: you can delete it." -ForegroundColor Yellow
    }
}

# 3. Packages: backend\.venv + backend\uv.lock
Write-Host "Installing packages into backend\.venv (a few minutes the first time) ..."
Push-Location $Backend
try {
    if ($NoDev) { uv sync --no-dev } else { uv sync }
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed. Check the messages above." }
} finally {
    Pop-Location
}
Write-Host "Python: $(& (Join-Path $Backend '.venv\Scripts\python.exe') --version)"

# 4. Settings file: backend\.env
$envFile = Join-Path $Backend ".env"
$oldEnv = Join-Path $Root ".env"
$needsEdit = $false
if (-not (Test-Path $envFile) -and (Test-Path $oldEnv)) {
    Move-Item $oldEnv $envFile
    Write-Host ".env moved from the project root to backend\.env (settings unchanged)" -ForegroundColor Yellow
} elseif (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $Backend ".env.example") $envFile
    Write-Host "backend\.env created from backend\.env.example" -ForegroundColor Yellow
    $needsEdit = $true
} else {
    Write-Host "backend\.env already exists (left unchanged)"
    if (Test-Path $oldEnv) {
        Write-Host "[WARN] A second .env is in the project root: it is NOT used. Delete it." -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Setup finished." -ForegroundColor Green
if ($needsEdit) {
    Write-Host "Next: notepad backend\.env  (set DB_PASSWORD to the lq_app password), then scripts\check_env.ps1" -ForegroundColor Yellow
} else {
    Write-Host "Next: scripts\check_env.ps1"
}
