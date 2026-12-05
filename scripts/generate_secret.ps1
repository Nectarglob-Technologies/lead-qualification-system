<#
.SYNOPSIS
    Creates a strong JWT_SECRET_KEY and writes it into .env (never shown).

.EXAMPLE
    scripts\generate_secret.ps1          # only if not set yet
    scripts\generate_secret.ps1 --force  # replace (logs everyone out)
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\generate_secret.py") @args
exit $LASTEXITCODE
