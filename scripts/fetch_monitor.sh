#!/usr/bin/env bash
# 10-minute progress monitor: coverage, disk, fetcher count, link delta.
set -u
DEST=${DEST:-D:/OperonSIAssets}
LOG="$DEST/monitor.log"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
while true; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  cov=$(python scripts/verify_assets.py D:/OperonSIAssets --summary 2>/dev/null | tail -1)
  free=$(python -c "import shutil;print(f'{shutil.disk_usage(\"D:/\").free/1e9:.0f}')")
  n=$(powershell.exe -NoLogo -NoProfile -Command "@(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { \$_.CommandLine -like '*fetch-assets*' }).Count" 2>/dev/null | tr -d '\r')
  nic() { powershell.exe -NoLogo -NoProfile -Command "(Get-NetAdapterStatistics | Measure-Object -Property ReceivedBytes -Sum).Sum" 2>/dev/null | tr -d '\r'; }
  a=$(nic); sleep 60; b=$(nic)
  mb=$(python -c "print(f'{(${b:-0}-${a:-0})/60/1e6:.2f}')")
  echo "$ts | fetchers=$n | free=${free}GB | MB/s=$mb | $cov" >> "$LOG"
  sleep 540
done
