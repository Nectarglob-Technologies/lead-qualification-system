<#
.SYNOPSIS
    Checks the frontend: types (also against the API contract), lint and tests.

.EXAMPLE
    scripts\test_frontend.ps1          # type check + lint + tests
    scripts\test_frontend.ps1 -Build   # also builds the production files (frontend\dist)
#>
[CmdletBinding()]
param(
    [switch]$Build
)

$ErrorActionPreference = "Stop"
# npm.cmd, not npm: the npm.ps1 wrapper misreads its arguments when called from a script
# ("Unknown command: pm").
$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "frontend")

if (-not (Test-Path "node_modules")) {
    Write-Host "[FAIL] Frontend packages not installed. Run scripts\setup_frontend.ps1 first." -ForegroundColor Red
    exit 1
}

$failed = $false
foreach ($step in @("typecheck", "lint", "test")) {
    Write-Host "--- npm run $step" -ForegroundColor Cyan
    & npm.cmd run --silent $step
    if ($LASTEXITCODE -ne 0) { $failed = $true; Write-Host "[FAIL] $step" -ForegroundColor Red }
}
if ($Build -and -not $failed) {
    Write-Host "--- npm run build" -ForegroundColor Cyan
    & npm.cmd run --silent build
    if ($LASTEXITCODE -ne 0) { $failed = $true }
}
if ($failed) { exit 1 }
Write-Host "[ OK ] Frontend checks passed" -ForegroundColor Green
exit 0
