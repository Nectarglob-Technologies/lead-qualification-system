<#
.SYNOPSIS
    Checks that LQA is ready to go live (settings, services, data, backups). Changes nothing.

.EXAMPLE
    scripts\check_go_live.ps1
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\check_go_live.py") @args
exit $LASTEXITCODE
