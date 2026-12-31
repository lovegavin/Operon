# Durable asset fetch loop: resumes from the state file, retries failures.
param(
  [string]$Repo = "\\wsl.localhost\Ubuntu-24.04\home\gavin\OperonSI",
  [string]$Root = "C:\OperonSITrial\root-gw54",
  [string]$Dest = "D:\OperonSIAssets",
  [int]$Concurrency = 32
)
New-Item -ItemType Directory -Path $Dest -Force | Out-Null
$log = Join-Path $Dest "fetch.log"
$statePath = Join-Path $Dest ".fetch-state.json"
Set-Location $Repo
$env:OPERONSI_FETCH_CHUNK_MIN = "67108864"
for ($i = 0; $i -lt 400; $i++) {
  "=== attempt $i $(Get-Date -Format s) ===" | Out-File -FilePath $log -Append -Encoding utf8
  python -m operonsi.root_cli --root $Root library-installer fetch-assets --dest $Dest --concurrency $Concurrency 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
  if (Test-Path $statePath) {
    try {
      $state = Get-Content $statePath -Raw | ConvertFrom-Json
      if ($state.result -and $state.result.failed -eq 0) {
        "=== complete $(Get-Date -Format s) ===" | Add-Content $log
        break
      }
    } catch { }
  }
  Start-Sleep -Seconds 30
}
