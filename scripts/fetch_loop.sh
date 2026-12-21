#!/usr/bin/env bash
# Durable fetch loop for the seed asset plan (keeps resuming from state).
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-D:/OperonAssets}"
LOG="$DEST/fetch.log"
CONC="${FETCH_CONCURRENCY:-32}"
export OPERON_FETCH_SKIP_HOSTS="${OPERON_FETCH_SKIP_HOSTS:-}"
mkdir -p "$DEST"
cd "$REPO"
GUARD=${GUARD_GB:-30}
for attempt in $(seq 1 400); do
  free_gb=$(python - <<'EOF'
import shutil,os
st=shutil.disk_usage("D:/")
print(int(st.free/1e9))
EOF
)
  if [ "$free_gb" -lt "$GUARD" ]; then
    echo "=== disk guard: free ${free_gb}GB < ${GUARD}GB, sleep 600 $(date -u +%FT%TZ) ===" >> "$LOG"
    sleep 600
    continue
  fi
  python scripts/fetch_coverage.py >> "$LOG" 2>&1
  echo "=== attempt $attempt $(date -u +%FT%TZ) concurrency $CONC subranges ${OPERON_FETCH_SUBRANGES:-4} free ${free_gb}GB ===" >> "$LOG"
  python -m operon.root_cli --root C:/OperonTrial/root-gw54 --json \
    library-installer fetch-assets --dest "$DEST" --concurrency "$CONC" >> "$LOG" 2>&1
  sleep 20
done
