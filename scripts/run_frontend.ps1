<#
.SYNOPSIS
    Starts the frontend at http://localhost:5173 (the API must run too: scripts\run_api.ps1).

.EXAMPLE
    scripts\run_frontend.ps1
    scripts\run_frontend.ps1 -ApiTarget http://127.0.0.1:8001   # API on another port
#>
[CmdletBinding()]
param(
    [string]$ApiTarget = ""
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
if ($ApiTarget) { $env:API_TARGET = $ApiTarget }
& npm.cmd run dev
exit $LASTEXITCODE
