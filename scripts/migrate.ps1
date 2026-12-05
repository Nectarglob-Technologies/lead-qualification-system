<#
.SYNOPSIS
    Database migrations (Alembic) using the admin login from .env.

.EXAMPLE
    scripts\migrate.ps1 current
    scripts\migrate.ps1 stamp            # once, on the existing database (marks baseline 0001)
    scripts\migrate.ps1 upgrade
    scripts\migrate.ps1 history
    scripts\migrate.ps1 new "add column x"
    scripts\migrate.ps1 downgrade -1
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\migrate.py") @args
exit $LASTEXITCODE
