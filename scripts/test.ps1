<#
.SYNOPSIS
    Runs the automated tests.

.EXAMPLE
    scripts\test.ps1                 # fast tests only (no database or Memurai needed)
    scripts\test.ps1 -Integration    # also tests the real PostgreSQL and Memurai connections
    scripts\test.ps1 -Live           # also makes real calls to Azure AI Foundry (a few tokens)
                                     # and read-only calls to the Dataverse sandbox
#>
[CmdletBinding()]
param(
    [switch]$Integration,
    [switch]$Live
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

# Tests live in backend\tests; pytest reads its settings from backend\pyproject.toml
Set-Location (Join-Path $Root "backend")
$pytestArgs = @("-m", "pytest")
if ($Integration) { $pytestArgs += "--integration" }
if ($Live) { $pytestArgs += "--live" }

& $venvPython @pytestArgs @args
exit $LASTEXITCODE
