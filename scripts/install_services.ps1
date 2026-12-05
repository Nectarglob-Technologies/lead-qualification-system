<#
.SYNOPSIS
    Production: runs LQA by itself on this Windows machine (no open windows needed).

.DESCRIPTION
    Creates four Windows scheduled tasks that start when the machine starts, run as SYSTEM,
    and restart if they stop:
        LQA API         scripts\run_api.ps1 -NoReload   (also serves the built web app)
        LQA Worker      scripts\run_worker.ps1          (background jobs)
        LQA Scheduler   scripts\run_scheduler.ps1       (when each job runs)
        LQA Backup      scripts\backup_db.ps1           (daily at 01:30)
    Output goes to logs\<name>.log. PostgreSQL and Memurai are already Windows services.
    Run in PowerShell opened as Administrator. Undo with -Uninstall.

.EXAMPLE
    scripts\install_services.ps1
    scripts\install_services.ps1 -Uninstall
#>
[CmdletBinding()]
param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "[FAIL] Open PowerShell as Administrator and run this again." -ForegroundColor Red
    exit 1
}
$tasks = @(
    @{ Name = "LQA API"; Script = "run_api.ps1"; Args = "-NoReload"; Log = "api" },
    @{ Name = "LQA Worker"; Script = "run_worker.ps1"; Args = ""; Log = "worker" },
    @{ Name = "LQA Scheduler"; Script = "run_scheduler.ps1"; Args = ""; Log = "scheduler" },
    @{ Name = "LQA Backup"; Script = "backup_db.ps1"; Args = ""; Log = "backup"; Daily = "01:30" }
)
if ($Uninstall) {
    foreach ($t in $tasks) {
        if (Get-ScheduledTask -TaskName $t.Name -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $t.Name -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $t.Name -Confirm:$false
            Write-Host "[OK] removed $($t.Name)"
        }
    }
    exit 0
}
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    Write-Host "[WARN] The web app is not built yet: cd frontend; npm run build" -ForegroundColor Yellow
}
$logs = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable -MultipleInstances IgnoreNew
foreach ($t in $tasks) {
    $script = Join-Path $Root "scripts\$($t.Script)"
    $log = Join-Path $logs "$($t.Log).log"
    $command = "& '$script' $($t.Args) *>> '$log'; exit `$LASTEXITCODE"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -Command `"$command`"" -WorkingDirectory $Root
    if ($t.Daily) {
        $trigger = New-ScheduledTaskTrigger -Daily -At $t.Daily
    } else {
        $trigger = New-ScheduledTaskTrigger -AtStartup
    }
    Register-ScheduledTask -TaskName $t.Name -Action $action -Trigger $trigger -Principal $principal `
        -Settings $settings -Force | Out-Null
    if (-not $t.Daily) { Start-ScheduledTask -TaskName $t.Name }
    Write-Host "[OK] $($t.Name)  (log: logs\$($t.Log).log)"
}
Write-Host ""
Write-Host "Check: Task Scheduler shows the four LQA tasks; System status shows the jobs running."
Write-Host "After an update: scripts\install_services.ps1 again (it restarts nothing by itself:"
Write-Host "  Stop-ScheduledTask / Start-ScheduledTask 'LQA API', 'LQA Worker', 'LQA Scheduler')."
