#!/usr/bin/env bash
set -euo pipefail
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/Operon"
PY="C:/Users/梦天曦/AppData/Local/Programs/Python/Python312/python.exe"
B="C:/Users/梦天曦/AppData/Local/OperonBuild"
V=5.12.21
cd "$REPO"
rm -rf "$B/releases/Operon-Studio-v$V-Windows-x64" "$B/releases/Operon-Studio-v$V-Windows-x64.zip"
PYTHONPATH="$REPO" "$PY" scripts/package_release.py --desktop "dist/Operon Studio" --output "$B/releases" \
  --runtime "$B/runtime-521/python" \
  --webview-bootstrapper "D:/Operon Studio/Operon/current/runtime/MicrosoftEdgeWebview2Setup.exe" \
  --base-library "D:/Operon Studio/Operon/workspace/tmp/fix/dist35/operon-library-main-v2.6.14.operon-library.zip" | tail -1
PYTHONPATH="$REPO" "$PY" scripts/build_setup.py --payload "$B/releases/Operon-Studio-v$V-Windows-x64.zip" \
  --output "$B/releases/Operon-Setup-$V.exe" --build-dir "$B/setup-build-521" --no-restore | tail -1
"$B/releases/Operon-Setup-$V.exe" --quiet --install-dir "D:\Operon Studio\Operon" --force \
  --result "$B/install-521.json" >/dev/null 2>&1 || true
cat "$B/install-521.json"
