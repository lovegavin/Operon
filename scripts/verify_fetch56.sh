#!/bin/bash
# Verify `library-installer fetch-assets` on a fresh build-56 install.
set -euo pipefail
ZIP="${1:-/c/OperonTrial/operon-0.0.0-56-windows-x86_64.zip}"
WHEEL="${2:-/c/OperonTrial/operon_library-operon-seed-0.0.0-py3-none-any.whl}"
BASE="${3:-/c/OperonTrial/fetch-verify}"
ROOT="$BASE/root"
rm -rf "$BASE" && mkdir -p "$BASE/pkg"
python - "$ZIP" "$BASE/pkg" <<'PY'
import sys, zipfile
zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])
PY
( cd "$BASE/pkg" && python install.py "C:/OperonTrial/fetch-verify/root" )
cd "$ROOT"
./bin/operon.cmd --json account bootstrap-token --token-file data/root/bootstrap-token >/dev/null
PW=$(./bin/operon.cmd --json account bootstrap --user admin --token-file data/root/bootstrap-token 2>&1 | grep -oP "for 'admin': \K\S+")
printf '%s\n' "$PW" | ./bin/operon.cmd --json login --user admin --password-stdin >/dev/null
TICKET=$(printf '%s\n' "$PW" | ./bin/operon.cmd --json elevated issue --purpose library-installer.install --password-stdin | grep -oP '"token": "\K[^"]+')
./bin/operon.cmd --ticket "$TICKET" --json library-installer install --file "$WHEEL" | grep -E '"(action|digest|name|version)"'
./bin/operon.cmd --json library-installer fetch-assets --dry-run | tee "$BASE/dry-run.json"
