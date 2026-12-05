<#
.SYNOPSIS
    Backs up the database to the backups folder and keeps the newest 14 (--keep N).

.EXAMPLE
    scripts\backup_db.ps1
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\backup_db.py") @args
exit $LASTEXITCODE
