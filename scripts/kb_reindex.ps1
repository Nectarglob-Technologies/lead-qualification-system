<#
.SYNOPSIS
    Embed knowledge-base pieces again with the current embedding model (Step 15).

.DESCRIPTION
    See scripts\kb_reindex.py for all options (or run with --help).
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\kb_reindex.py") @args
exit $LASTEXITCODE
