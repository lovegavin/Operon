#!/usr/bin/env bash
set -euo pipefail
REPO=/home/gavin/Operon
BUILD=/mnt/c/Users/梦天曦/AppData/Local/OperonBuild
WINBUILD='C:\Users\梦天曦\AppData\Local\OperonBuild'
PY="/mnt/d/Operon Studio/Operon/current/runtime/python/python.exe"
PORTABLE="$BUILD/portable-python/cpython-3.11.18-windows-x86_64-none"
PORTABLE_WIN="$WINBUILD\\portable-python\\cpython-3.11.18-windows-x86_64-none"
OUT="$BUILD/release-5132"
OUT_WIN="$WINBUILD\\release-5132"
RUNTIME_WIN="$WINBUILD\\runtime-5132\\python"
NODE=/mnt/c/Users/梦天曦/AppData/Local/Microsoft/WinGet/Packages/OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe/node-v24.20.0-win-x64/node.exe
cd "$REPO"
echo "== version"
"$PY" scripts/check_version_consistency.py
echo "== frontend"
rm -rf "$BUILD/frontend/src" "$BUILD/frontend/public"
cp -r frontend/src "$BUILD/frontend/src"
cp -r frontend/public "$BUILD/frontend/public" 2>/dev/null || true
cp frontend/index.html frontend/tsconfig.json frontend/vite.config.ts frontend/package.json frontend/package-lock.json "$BUILD/frontend/"
cd "$BUILD/frontend"
"$NODE" node_modules/typescript/bin/tsc -b
"$NODE" node_modules/vite/bin/vite.js build
cd "$REPO"
rm -rf frontend/dist && cp -r "$BUILD/frontend/dist" frontend/dist
rm -rf "dist/Operon Studio/frontend" && cp -r frontend/dist "dist/Operon Studio/frontend"
echo "== runtime"
rm -rf "$BUILD/runtime-5132" "$OUT"
mkdir -p "$OUT"
PIP_INDEX_URL=https://pypi.org/simple "$PY" scripts/build_runtime.py --python-home "$PORTABLE_WIN" --output "$RUNTIME_WIN" > "$OUT/runtime.log" 2>&1 || { tail -40 "$OUT/runtime.log"; exit 1; }
tail -3 "$OUT/runtime.log"
echo "== library zip"
"$BUILD/runtime-5132/python/python.exe" -m operon_library_builder build --source library/seed --output "$OUT_WIN\\lib" --name main --version 2.6.24 --minimum-application 5.13.2 > "$OUT/library.log" 2>&1 || { tail -40 "$OUT/library.log"; exit 1; }
LIBZIP=$(ls "$OUT"/lib/*.operon-library.zip | head -1)
LIBZIP_WIN=$(wslpath -w "$LIBZIP")
echo "libzip=$LIBZIP"
echo "== package"
PYTHONUTF8=1 "$BUILD/runtime-5132/python/python.exe" scripts/package_release.py --desktop "dist/Operon Studio" --runtime "$RUNTIME_WIN" --base-library "$LIBZIP_WIN" --output "$OUT_WIN\\payload" > "$OUT/package.log" 2>&1 || { tail -40 "$OUT/package.log"; exit 1; }
PAYLOAD=$(ls "$OUT"/payload/*.zip | head -1)
PAYLOAD_WIN=$(wslpath -w "$PAYLOAD")
echo "payload=$PAYLOAD"
echo "== setup"
"$BUILD/runtime-5132/python/python.exe" scripts/build_setup.py --payload "$PAYLOAD_WIN" --output "$OUT_WIN\\Operon-Setup-5.13.2.exe" --build-dir "$OUT_WIN\\setup-build" > "$OUT/setup.log" 2>&1 || { tail -40 "$OUT/setup.log"; exit 1; }
echo DONE-5132
