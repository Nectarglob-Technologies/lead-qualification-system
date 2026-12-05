<#
.SYNOPSIS
    Load the sample leads into the Dataverse sandbox as TEST data, or remove that test data.

.DESCRIPTION
    See scripts\dataverse_seed.py for all options (or run with --help).
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\dataverse_seed.py") @args
exit $LASTEXITCODE
