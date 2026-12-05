<#
.SYNOPSIS
    Creates an admin user (password typed twice, hidden).

.EXAMPLE
    scripts\create_admin.ps1
    scripts\create_admin.ps1 --name "Anjali Rao" --email anjali@example.com
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\create_admin.py") @args
exit $LASTEXITCODE
