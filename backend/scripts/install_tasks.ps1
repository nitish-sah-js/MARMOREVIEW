# Make the server start with the PC, and the backup run every night. Run it once, in a
# PowerShell opened as administrator, signed in as the person who set the app up:
#
#   powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1
#   ... -Remove          takes both tasks away and stops the server they started
#   ... -BackupAt 21:30  another time (default 03:00; a PC that was off does it when it is on)
param([switch]$Remove, [string]$BackupAt = '03:00')
$ErrorActionPreference = 'Stop'

$me = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$me).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Open PowerShell with "Run as administrator" and run this again.'
    exit 1
}
$backend = Split-Path $PSScriptRoot -Parent
$server = 'Marble Visualizer server'
$backup = 'Marble Visualizer backup'

# The task and everything it started: the loop of serve.ps1 and the server under it.
function Stop-ServerTask {
    if (-not (Get-ScheduledTask -TaskName $server -ErrorAction SilentlyContinue)) { return }
    $all = Get-CimInstance Win32_Process
    $going = @($all | Where-Object { $_.Name -eq 'powershell.exe' -and $_.CommandLine -like "*-File*$backend\scripts\serve.ps1*" })
    for ($i = 0; $i -lt $going.Count; $i++) {
        $going += @($all | Where-Object { $_.ParentProcessId -eq $going[$i].ProcessId -and $going.ProcessId -notcontains $_.ProcessId })
    }
    Stop-ScheduledTask -TaskName $server
    foreach ($p in $going) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
}

Stop-ServerTask
foreach ($name in $server, $backup) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $name -Confirm:$false }
}
if ($Remove) { Write-Host 'Both tasks are gone.'; exit 0 }

# As this person, whether signed in to Windows or not, and without keeping a password (S4U):
# the models are in this person's own cache.
$who = New-ScheduledTaskPrincipal -UserId $me.Name -LogonType S4U -RunLevel Limited

$run = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $backend `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$backend\scripts\serve.ps1`""
# Priority 4: a task's own default (7) is below every other program's.
$set = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -Priority 4
Register-ScheduledTask -TaskName $server -Action $run -Principal $who -Settings $set `
    -Trigger (New-ScheduledTaskTrigger -AtStartup) | Out-Null

$run = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $backend `
    -Argument '/c ".venv\Scripts\python.exe scripts\backup.py >> backup.log 2>&1"'
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $backup -Action $run -Principal $who -Settings $set `
    -Trigger (New-ScheduledTaskTrigger -Daily -At $BackupAt) | Out-Null

Start-ScheduledTask -TaskName $server
Write-Host "Done. The server starts with the PC (log: $backend\serve.log)."
Write-Host "The backup runs every day at $BackupAt (log: $backend\backup.log). Try it now:"
Write-Host "  Start-ScheduledTask -TaskName '$backup'"
