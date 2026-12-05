$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Virtual environment not found. Run scripts\setup.ps1 first." }
& $Python (Join-Path $PSScriptRoot "whatsapp_worker.py") @args
exit $LASTEXITCODE
