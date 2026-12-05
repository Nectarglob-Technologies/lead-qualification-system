<#
.SYNOPSIS
    Starts the job clock (Celery Beat): it starts each background job on time.

.DESCRIPTION
    Needs scripts\run_worker.ps1 running too (the worker does the work). Run only ONE scheduler.
    Keep it running in its own window (Ctrl+C to stop).
    Needs Memurai (REDIS_URL) and PostgreSQL running. See System status for each job's last run.

.EXAMPLE
    scripts\run_scheduler.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}
$state = Join-Path $Root ".celery"
New-Item -ItemType Directory -Force -Path $state | Out-Null
Set-Location (Join-Path $Root "backend")
$env:PYTHONPATH = (Join-Path $Root "backend")

& $venvPython -m celery -A "app.jobs.celery_app:celery" beat --loglevel=INFO --schedule (Join-Path $state "beat-schedule")
exit $LASTEXITCODE
