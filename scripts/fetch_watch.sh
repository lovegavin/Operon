#!/usr/bin/env bash
# Snapshot fetch progress and offline verification for asset-fetch evidence.
set -u
ROOT=${ROOT:-C:/OperonSITrial/root-gw54}
DEST=${DEST:-D:/OperonSIAssets}
EV=${EV:-docs/audit/1.0.0/e2e-evidence/asset-fetch/snapshots}
INTERVAL=${INTERVAL:-1800}
mkdir -p "$EV"
while true; do
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  python -m operonsi.root_cli --root "$ROOT" --json library-installer fetch-status --dest "$DEST" > "$EV/status-$ts.json" 2>/dev/null
  python -m operonsi.root_cli --root "$ROOT" --json library-installer verify-assets --dest "$DEST" --digest-limit 4 > "$EV/verify-$ts.json" 2>/dev/null
  echo "$ts snapshot written"
  sleep "$INTERVAL"
done
