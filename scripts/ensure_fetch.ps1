# Watchdog: keep exactly one asset fetch running, restart it when stalled.
$ErrorActionPreference = "SilentlyContinue"
$root = "C:/OperonSITrial/root-gw54"
$dest = "D:/OperonSIAssets"
$log  = "D:/OperonSIAssets/fetch.log"
$repo = "\\wsl.localhost\Ubuntu-24.04\home\gavin\OperonSI"
$state = Join-Path $dest ".fetch-state.json"
$samples = Join-Path $dest ".fetch-samples.jsonl"

$fetchers = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*fetch-assets*" })

$stalled = $false
if ($fetchers.Count -gt 0) {
    $stamp = (Get-Item $samples).LastWriteTime
    if (-not $stamp) { $stamp = (Get-Item $state).LastWriteTime }
    if ($stamp -and ((Get-Date) - $stamp).TotalMinutes -gt 20) { $stalled = $true }
    if ($stalled) {
        foreach ($p in $fetchers) { Stop-Process -Id $p.ProcessId -Force }
        Start-Sleep -Seconds 3
        Add-Content -Path $log -Value "=== watchdog restart (stalled 20+ min) $(Get-Date -Format o) ==="
    } else {
        exit 0
    }
}

$cmd = "set PYTHONPATH=$repo&& cd /d C:\OperonSITrial && python -m operonsi.root_cli --root $root library-installer fetch-assets --dest $dest --concurrency 32 >> `"$log`" 2>&1"
Start-Process -FilePath "cmd.exe" -ArgumentList "/c", $cmd -WindowStyle Hidden
exit 0
