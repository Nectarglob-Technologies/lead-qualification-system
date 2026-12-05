<#
.SYNOPSIS
    Refreshes the frontend's API types from the backend (no running server needed).

.DESCRIPTION
    1. scripts\export_openapi.py writes frontend\openapi.json from the FastAPI app.
    2. openapi-typescript turns it into frontend\src\api\schema.d.ts.
    Run it after a backend change to an API response; then scripts\test_frontend.ps1 shows
    where the frontend no longer matches (src\api\contract.ts). Commit both files.

.EXAMPLE
    scripts\gen_api_types.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
# npm.cmd, not npm: the npm.ps1 wrapper misreads its arguments when called from a script
# ("Unknown command: pm").
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] Virtual environment not found. Run scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}
if (-not (Test-Path (Join-Path $Root "frontend\node_modules"))) {
    Write-Host "[FAIL] Frontend packages not installed. Run scripts\setup_frontend.ps1 first." -ForegroundColor Red
    exit 1
}

& $venvPython (Join-Path $Root "scripts\export_openapi.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Set-Location (Join-Path $Root "frontend")
& npm.cmd run --silent gen:api
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[ OK ] frontend\src\api\schema.d.ts updated" -ForegroundColor Green
exit 0
