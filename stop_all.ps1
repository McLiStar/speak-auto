$root = $PSScriptRoot

if (Test-Path "$root\state\driver.pid") {
    $driverId = [int]((Get-Content "$root\state\driver.pid" -Raw).Trim())
    if (Get-Process -Id $driverId -ErrorAction SilentlyContinue) {
        Stop-Process -Id $driverId -Force -ErrorAction SilentlyContinue
        Write-Output "Stopped driver PID $driverId"
    }
}

Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
    $_.CommandLine -like '*speak_auto\run_more.py*'
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Output "Stopped python driver PID $($_.ProcessId)"
}

foreach ($port in 8085, 8086) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Output "Stopped TTS port $port PID $($conn.OwningProcess)"
    }
}
