$root = $PSScriptRoot
& "$root\stop_all.ps1"

Push-Location $root
python "$root\refresh_token_from_edge.py"
$code = $LASTEXITCODE
Pop-Location

if ($code -ne 0) {
    Write-Output 'Token refresh failed; driver_state was NOT cleared.'
    exit $code
}

Remove-Item "$root\state\driver_state.json" -ErrorAction SilentlyContinue
Remove-Item "$root\state\driver.pid" -ErrorAction SilentlyContinue
Write-Output 'New-account token written and driver_state cleared.'
Write-Output "Now run: powershell -ExecutionPolicy Bypass -File `"$root\run_driver.ps1`""
