<#
.SYNOPSIS
    Checks code style and common mistakes with ruff.

.EXAMPLE
    scripts\lint.ps1         # report problems only
    scripts\lint.ps1 -Fix    # fix what can be fixed automatically and format the code
#>
[CmdletBinding()]
param(
    [switch]$Fix
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$ruff = Join-Path $Root "backend\.venv\Scripts\ruff.exe"
if (-not (Test-Path $ruff)) {
    Write-Host "[FAIL] ruff not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

# One ruff configuration (backend\pyproject.toml) for the backend and the scripts folder
$config = @("--config", (Join-Path $Root "backend\pyproject.toml"))
$targets = @("backend", "scripts")
if ($Fix) {
    & $ruff check @config --fix @targets
    & $ruff format @config @targets
} else {
    & $ruff check @config @targets
    $checkResult = $LASTEXITCODE
    & $ruff format @config --check @targets
    if ($checkResult -ne 0) { exit $checkResult }
}
exit $LASTEXITCODE
