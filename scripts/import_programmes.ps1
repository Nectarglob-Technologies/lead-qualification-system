<#
.SYNOPSIS
    Imports programmes from a CSV file (dry run unless --apply is given).

.EXAMPLE
    scripts\import_programmes.ps1 docs\programmes_template.csv
    scripts\import_programmes.ps1 my_programmes.csv --apply --actor admin@example.com
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\import_programmes.py") @args
exit $LASTEXITCODE
