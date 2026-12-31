#!/usr/bin/env bash
# Emergency disk guard: stop the asset fetcher when D: headroom gets critical.
set -u
FLOOR_MB="${1:-40000}"
while true; do
  FREE_MB=$(powershell.exe -NoLogo -NoProfile -Command "[math]::Floor((Get-PSDrive D).Free/1MB)" 2>/dev/null | tr -d '\r')
  if [ -n "$FREE_MB" ] && [ "$FREE_MB" -lt "$FLOOR_MB" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) disk floor reached: ${FREE_MB}MB free" >> D:/OperonSIAssets/disk-guard.log
    powershell.exe -NoLogo -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*fetch-assets*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >/dev/null 2>&1
    sleep 300
  fi
  sleep 60
done
