<#
.SYNOPSIS
    Checks Python, the virtual environment, packages, .env, PostgreSQL and Memurai.

.EXAMPLE
    scripts\check_env.ps1
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\check_env.py")
exit $LASTEXITCODE
