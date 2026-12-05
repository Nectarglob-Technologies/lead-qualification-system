<#
.SYNOPSIS
    Tests the AI gateway with the settings in .env (chat and/or embedding deployment).

.EXAMPLE
    scripts\ai_check.ps1                 # chat and embeddings
    scripts\ai_check.ps1 --part chat     # only the chat deployment
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\ai_check.py") @args
exit $LASTEXITCODE
