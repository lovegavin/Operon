#!/usr/bin/env bash
# Build Operon Studio 5.12.25 with library 2.6.15 and produce the setup exe.
# Mirrors scripts/_release_521c.sh; the 5.12.22 script lived in
# D:/Operon Studio/Operon/workspace/tmp/release522.sh because the build tree is
# outside the repository.
set -e
set -o pipefail
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/Operon"
BUILD="C:/Users/梦天曦/AppData/Local/OperonBuild"
NODE="C:/Users/梦天曦/AppData/Local/Microsoft/WinGet/Packages/OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe/node-v24.20.0-win-x64"
PY="D:/Operon Studio/Operon/current/runtime/python/python.exe"
LIBZIP="D:/Operon Studio/Operon/workspace/tmp/fix/dist36/operon-library-main-v2.6.15.operon-library.zip"
OUT="D:/Operon Studio/Operon/workspace/tmp"
cd "$REPO"
echo "== bump 5.12.24 -> 5.12.25"
PYTHONUTF8=1 "$PY" - <<'PYY'
from pathlib import Path
for rel in ("pyproject.toml", "operon/__init__.py", "frontend/package.json",
            "frontend/package-lock.json"):
    p = Path(rel)
    s = p.read_text(encoding="utf-8")
    new = s.replace("5.12.24", "5.12.25")
    assert new != s, rel
    p.write_text(new, encoding="utf-8", newline="\n")
print("bumped")
PYY
echo "== frontend"
rm -rf "$BUILD/frontend/src" "$BUILD/frontend/public"
cp -r frontend/src "$BUILD/frontend/src"
cp -r frontend/public "$BUILD/frontend/public" 2>/dev/null || true
cp frontend/index.html frontend/tsconfig.json frontend/vite.config.ts \
   frontend/package.json frontend/package-lock.json "$BUILD/frontend/"
cd "$BUILD/frontend"
PATH="$NODE:$PATH" "$NODE/node.exe" node_modules/typescript/bin/tsc -b 2>&1 | tail -3
PATH="$NODE:$PATH" "$NODE/node.exe" node_modules/vite/bin/vite.js build 2>&1 | tail -4
grep -o '"5\.12\.25"' dist/assets/*.js | head -2 || true
cd "$REPO"
rm -rf frontend/dist && cp -r "$BUILD/frontend/dist" frontend/dist
echo "== runtime"
"$PY" scripts/build_runtime.py --python-home "$BUILD/portable-python/cpython-3.11.18-windows-x86_64-none" --output "$BUILD/runtime-525/python" 2>&1 | tail -3
echo "== desktop"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop.ps1 -SkipFrontend 2>&1 | tail -3
echo "== package"
PYTHONPATH="$REPO" "$PY" scripts/package_release.py --runtime "$BUILD/runtime-525/python" \
    --base-library "$LIBZIP" --output "$OUT/dist-525" 2>&1 | tail -4
echo "== setup"
"$PY" scripts/build_setup.py --payload "$OUT/dist-525/Operon-Studio-v5.12.25-Windows-x64.zip" \
    --output "$OUT/Operon-Setup-5.12.25.exe" --build-dir "$OUT/setup-build-525" 2>&1 | tail -3
echo DONE-525
