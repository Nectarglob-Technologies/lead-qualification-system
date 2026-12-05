<#
.SYNOPSIS
    Removes SAMPLE leads from CSV imports. Shows a preview; deletes only with --apply after typing DELETE.

.EXAMPLE
    scripts\clear_sample_leads.ps1
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\clear_sample_leads.py") @args
exit $LASTEXITCODE
