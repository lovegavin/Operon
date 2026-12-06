#!/usr/bin/env bash
# One-shot 5.12.21 release: bump, frontend, runtime, desktop, package, setup, install.
set -euo pipefail
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/Operon"
PY="C:/Users/梦天曦/AppData/Local/Programs/Python/Python312/python.exe"
APP_PY="D:/Operon Studio/Operon/current/runtime/python/python.exe"
B="C:/Users/梦天曦/AppData/Local/OperonBuild"
V=5.12.21
cd "$REPO"

PYTHONUTF8=1 "$PY" - <<'PY'
import json, pathlib, re
root = pathlib.Path('.')
p = root/'pyproject.toml'; s = p.read_text(encoding='utf-8')
s2 = re.sub(r'(?m)^version = "5\.12\.20"$', 'version = "5.12.21"', s, count=1)
assert s2 != s; p.write_text(s2, encoding='utf-8')
i = root/'operon/__init__.py'; t = i.read_text(encoding='utf-8')
t2 = t.replace('__version__ = "5.12.20"', '__version__ = "5.12.21"', 1)
assert t2 != t; i.write_text(t2, encoding='utf-8')
for name in ('frontend/package.json', 'frontend/package-lock.json'):
    f = root/name; data = json.loads(f.read_text(encoding='utf-8'))
    data['version'] = '5.12.21'
    if name.endswith('package-lock.json'):
        data['packages']['']['version'] = '5.12.21'
    f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
print('bumped 5.12.21')
PY

robocopy "$REPO/frontend/src" "$B/frontend/src" /MIR /NFL /NDL /NJH /NJS /NP >/dev/null || true
cp "$REPO/frontend/package.json" "$B/frontend/package.json"
cd "$B/frontend"
NODE="C:/Users/梦天曦/AppData/Local/Microsoft/WinGet/Packages/OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe/node-v24.20.0-win-x64/node.exe"
"$NODE" node_modules/vite/bin/vite.js build >/dev/null 2>&1
grep -l '"5.12.21"' dist/assets/*.js | head -1
robocopy dist "$REPO/frontend/dist" /MIR /NFL /NDL /NJH /NJS /NP >/dev/null || true

cd "$REPO"
PYTHONPATH="$REPO" "$PY" scripts/build_runtime.py \
  --python-home "$B/portable-python/cpython-3.11.18-windows-x86_64-none" \
  --output "$B/runtime-521/python" >/dev/null
echo "runtime ok"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop.ps1 -SkipFrontend >/dev/null
echo "desktop ok"

rm -rf "$B/releases/Operon-Studio-v$V-Windows-x64"
PYTHONPATH="$REPO" "$PY" scripts/package_release.py --desktop "dist/Operon Studio" --output "$B/releases" \
  --runtime "$B/runtime-521/python" \
  --webview-bootstrapper "D:/Operon Studio/Operon/current/runtime/MicrosoftEdgeWebview2Setup.exe" \
  --base-library "D:/Operon Studio/Operon/workspace/tmp/fix/dist35/operon-library-main-v2.6.14.operon-library.zip" | tail -1

PYTHONPATH="$REPO" "$PY" scripts/build_setup.py --payload "$B/releases/Operon-Studio-v$V-Windows-x64.zip" \
  --output "$B/releases/Operon-Setup-$V.exe" --build-dir "$B/setup-build-521" --no-restore | tail -1

"$B/releases/Operon-Setup-$V.exe" --quiet --install-dir "D:\Operon Studio\Operon" --force \
  --result "$B/install-521.json" >/dev/null 2>&1 || true
cat "$B/install-521.json"
