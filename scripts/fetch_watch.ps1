# Periodically snapshot fetch progress and offline verification (asset-fetch evidence).
param(
  [string]$Root = "C:/OperonSITrial/root-gw54",
  [string]$Dest = "D:/OperonSIAssets",
  [string]$Evidence = "docs/audit/1.0.0/e2e-evidence/asset-fetch/snapshots",
  [int]$IntervalSeconds = 1800
)
$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -ItemType Directory -Force -Path $Evidence | Out-Null
while ($true) {
  $ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
  & python -m operonsi.root_cli --root $Root --json library-installer fetch-status --dest $Dest 2>$null |
    Out-File -Encoding utf8 (Join-Path $Evidence "status-$ts.json")
  & python -m operonsi.root_cli --root $Root --json library-installer verify-assets --dest $Dest --digest-limit 4 2>$null |
    Out-File -Encoding utf8 (Join-Path $Evidence "verify-$ts.json")
  Write-Output "$ts snapshot written"
  Start-Sleep -Seconds $IntervalSeconds
}
