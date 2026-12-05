<#
.SYNOPSIS
    Check the CRM connector with the settings in .env. Reads only; writes nothing anywhere.

.DESCRIPTION
    See scripts\crm_check.py for all options (or run with --help).
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\crm_check.py") @args
exit $LASTEXITCODE
