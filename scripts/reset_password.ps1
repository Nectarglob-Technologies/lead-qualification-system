<#
.SYNOPSIS
    Sets a new password for a staff user, unlocks the account and logs them out everywhere.

.EXAMPLE
    scripts\reset_password.ps1 --email counsellor@example.com
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\reset_password.py") @args
exit $LASTEXITCODE
