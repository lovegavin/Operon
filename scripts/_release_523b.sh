#!/usr/bin/env bash
# Resume the 5.12.23 build after the portability-audit fix: package + setup only.
set -e
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/Operon"
PY="D:/Operon Studio/Operon/current/runtime/python/python.exe"
LIBZIP="D:/Operon Studio/Operon/workspace/tmp/fix/dist35/operon-library-main-v2.6.14.operon-library.zip"
OUT="D:/Operon Studio/Operon/workspace/tmp"
cd "$REPO"
rm -rf "$OUT/dist-523" "$OUT/setup-build-523"
echo "== package"
PYTHONPATH="$REPO" "$PY" scripts/package_release.py --runtime "C:/Users/梦天曦/AppData/Local/OperonBuild/runtime-523/python" \
    --base-library "$LIBZIP" --output "$OUT/dist-523" 2>&1 | tail -4
echo "== setup"
"$PY" scripts/build_setup.py --payload "$OUT/dist-523/Operon-Studio-v5.12.23-Windows-x64.zip" \
    --output "$OUT/Operon-Setup-5.12.23.exe" --build-dir "$OUT/setup-build-523" 2>&1 | tail -3
ls -la "$OUT/dist-523" "$OUT/Operon-Setup-5.12.23.exe"
echo DONE-523b
