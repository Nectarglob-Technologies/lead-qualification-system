<#
.SYNOPSIS
    Imports leads (or CRM history with --history) from CSV / Excel. Dry run unless --apply.

.EXAMPLE
    scripts\import_leads.ps1 docs\sample_leads.csv
    scripts\import_leads.ps1 docs\sample_leads.csv --apply --actor admin@example.com
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\import_leads.py") @args
exit $LASTEXITCODE
