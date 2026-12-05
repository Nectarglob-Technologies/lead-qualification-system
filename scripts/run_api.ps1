<#
.SYNOPSIS
    Starts the API server. Host and port come from .env (default http://127.0.0.1:8000).

.EXAMPLE
    scripts\run_api.ps1            # restarts automatically when code changes
    scripts\run_api.ps1 -NoReload  # no automatic restart
#>
[CmdletBinding()]
param(
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

$runArgs = @((Join-Path $Root "scripts\run_api.py"))
if ($NoReload) { $runArgs += "--no-reload" }

& $venvPython @runArgs
exit $LASTEXITCODE
