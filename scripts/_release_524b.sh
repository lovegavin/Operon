#!/usr/bin/env bash
# Continue the 5.12.24 build after the frontend bundle already exists in the build tree.
# The first pass stopped on `grep ... | head` (SIGPIPE) with pipefail enabled.
set -e
set -o pipefail
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/Operon"
BUILD="C:/Users/梦天曦/AppData/Local/OperonBuild"
PY="D:/Operon Studio/Operon/current/runtime/python/python.exe"
LIBZIP="D:/Operon Studio/Operon/workspace/tmp/fix/dist35/operon-library-main-v2.6.14.operon-library.zip"
OUT="D:/Operon Studio/Operon/workspace/tmp"
cd "$REPO"
echo "== frontend dist"
grep -o '"5\.12\.24"' "$BUILD/frontend/dist/assets/"*.js | head -2 || true
rm -rf frontend/dist
cp -r "$BUILD/frontend/dist" frontend/dist
ls frontend/dist/assets | head -3
echo "== runtime"
"$PY" scripts/build_runtime.py --python-home "$BUILD/portable-python/cpython-3.11.18-windows-x86_64-none" --output "$BUILD/runtime-524/python" 2>&1 | tail -3
echo "== desktop"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop.ps1 -SkipFrontend 2>&1 | tail -3
echo "== package"
PYTHONPATH="$REPO" "$PY" scripts/package_release.py --runtime "$BUILD/runtime-524/python" \
    --base-library "$LIBZIP" --output "$OUT/dist-524" 2>&1 | tail -4
echo "== setup"
"$PY" scripts/build_setup.py --payload "$OUT/dist-524/Operon-Studio-v5.12.24-Windows-x64.zip" \
    --output "$OUT/Operon-Setup-5.12.24.exe" --build-dir "$OUT/setup-build-524" 2>&1 | tail -3
echo DONE-524
