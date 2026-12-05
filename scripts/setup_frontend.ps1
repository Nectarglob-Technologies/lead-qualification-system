<#
.SYNOPSIS
    Installs the frontend packages (Node.js 22 LTS needed) and creates the API types.

.EXAMPLE
    scripts\setup_frontend.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
# npm.cmd, not npm: the npm.ps1 wrapper misreads its arguments when called from a script
# ("Unknown command: pm").
$Root = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Root "frontend"

$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    Write-Host "[FAIL] Node.js not found. Install Node.js 22 LTS from https://nodejs.org (tick 'Add to PATH'), then open a new PowerShell window." -ForegroundColor Red
    exit 1
}
$version = (& node --version).TrimStart("v")
$major = [int]($version.Split(".")[0])
if ($major -lt 22) {
    Write-Host "[FAIL] Node.js $version found; version 22 or newer is needed." -ForegroundColor Red
    exit 1
}
Write-Host "[ OK ] Node.js $version"

Set-Location $Frontend
if (Test-Path "package-lock.json") {
    & npm.cmd ci
} else {
    & npm.cmd install   # first time: creates package-lock.json (commit it)
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[ OK ] Frontend packages installed"

& (Join-Path $Root "scripts\gen_api_types.ps1")
exit $LASTEXITCODE
