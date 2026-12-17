# The server, kept running: started again when it stops (the database was not up yet
# after a restart of the PC, a crash). `install_tasks.ps1` starts this with the PC.
#
#   powershell -ExecutionPolicy Bypass -File backend\scripts\serve.ps1
#
# It listens on this PC only: the Cloudflare tunnel is what reaches it from outside.
# With -Worker it keeps a GPU worker running instead (`app/worker.py`), on a PC of its own.
param([int]$Port = 8000, [switch]$Worker)

$backend = Split-Path $PSScriptRoot -Parent
Set-Location $backend
$log = Join-Path $backend $(if ($Worker) { 'worker.log' } else { 'serve.log' })
$python = Join-Path $backend '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
# The forwarded address is trusted from this PC only, so the sign-in limits see the real caller.
$run = if ($Worker) { 'app.worker' } else { "uvicorn app.main:app --host 127.0.0.1 --port $Port --forwarded-allow-ips 127.0.0.1" }

while ($true) {
    # A server started by hand holds the port: wait for it to go, do not load the models beside it.
    while (-not $Worker -and (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 10 }
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 20MB) { Move-Item $log "$log.old" -Force }
    Add-Content $log "--- $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') starting $run" -Encoding UTF8
    # cmd joins the two outputs: PowerShell 5.1 would wrap every log line as an error.
    cmd /c "`"$python`" -m $run >> `"$log`" 2>&1"
    Add-Content $log "--- $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') stopped (exit $LASTEXITCODE)" -Encoding UTF8
    Start-Sleep -Seconds 10
}
