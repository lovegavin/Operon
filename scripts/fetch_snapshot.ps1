# Periodic asset-fetch snapshot: status + verify into evidence/snapshots.
$ErrorActionPreference = "SilentlyContinue"
$root = "C:/OperonSITrial/root-gw54"
$dest = "D:/OperonSIAssets"
$repo = "\\wsl.localhost\Ubuntu-24.04\home\gavin\OperonSI"
$snap = Join-Path $repo "docs/audit/1.0.0/e2e-evidence/asset-fetch/snapshots"
New-Item -ItemType Directory -Path $snap -Force | Out-Null
$ts = Get-Date -Format "yyyyMMddTHHmmssZ"
$env:PYTHONPATH = $repo
Set-Location "C:\OperonSITrial"
& python -m operonsi.root_cli --root $root --json library-installer fetch-status --dest $dest 2>$null |
    Out-File -FilePath (Join-Path $snap "status-$ts.json") -Encoding utf8
& python -m operonsi.root_cli --root $root --json library-installer verify-assets --dest $dest --digest-limit 2 2>$null |
    Out-File -FilePath (Join-Path $snap "verify-$ts.json") -Encoding utf8
& python $repo/scripts/fetch_report.py --root $root --dest $dest --out (Join-Path $repo "docs/audit/1.0.0/e2e-evidence/asset-fetch/PROGRESS.md") 2>$null | Out-Null
Get-ChildItem $snap -Filter "status-*.json" | Sort-Object Name -Descending |
    Select-Object -Skip 96 | ForEach-Object { Remove-Item $_.FullName -Force }
exit 0
