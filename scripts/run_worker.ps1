<#
.SYNOPSIS
    Starts the background job worker (Celery, Windows-safe solo mode).

.DESCRIPTION
    Runs the jobs that scripts\run_scheduler.ps1 starts: WhatsApp and email rounds, campaigns,
    deadlines, nightly rescoring. Keep it running in its own window (Ctrl+C to stop).
    Needs Memurai (REDIS_URL) and PostgreSQL running. See System status for each job's last run.

.EXAMPLE
    scripts\run_worker.ps1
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

& $venvPython -m celery -A "app.jobs.celery_app:celery" worker --pool=solo --loglevel=INFO "--hostname=lqa-worker@%h"
exit $LASTEXITCODE
