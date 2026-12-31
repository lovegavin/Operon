#!/usr/bin/env bash
# Sample fetch throughput every 10 minutes into D:/OperonSIAssets/rate.csv.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
for _ in $(seq 1 5000); do
  python scripts/sample_rate.py >> D:/OperonSIAssets/rate.log 2>&1
  sleep 600
done
