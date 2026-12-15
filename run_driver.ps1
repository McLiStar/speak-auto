$root = $PSScriptRoot
$logs = "$root\logs"
$stateDir = "$root\state"
New-Item -ItemType Directory -Force $logs, $stateDir | Out-Null

if (Test-Path "$logs\driver.log") {
    $ts = Get-Date -Format 'yyyyMMdd_HHmmss'
    Copy-Item "$logs\driver.log" "$logs\driver_$ts.log" -Force
}

$py = (Get-Command python).Source
$p = Start-Process -FilePath $py -ArgumentList "$root\run_more.py" `
    -WorkingDirectory $root -WindowStyle Hidden `
    -RedirectStandardOutput "$logs\driver.log" `
    -RedirectStandardError "$logs\driver.err.log" -PassThru
$p.Id | Set-Content "$stateDir\driver.pid"
Write-Output "Driver started: PID $($p.Id)"
Write-Output "Log: $logs\driver.log"
Start-Sleep -Seconds 2
if (Test-Path "$logs\driver.log") {
    Get-Content "$logs\driver.log" -Tail 5 -Encoding UTF8
}
