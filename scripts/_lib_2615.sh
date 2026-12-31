#!/usr/bin/env bash
# Build library main-v2.6.15 (FIX-086 declarations + the operator fixes of this round).
set -e
set -o pipefail
REPO="//wsl.localhost/Ubuntu-24.04/home/gavin/OperonSI"
PY="D:/OperonSI Studio/OperonSI/current/runtime/python/python.exe"
OUT="D:/OperonSI Studio/OperonSI/workspace/tmp/fix/dist36"
cd "$REPO"
PYTHONUTF8=1 "$PY" - <<'PYY'
from pathlib import Path
import json
from pathlib import Path
for rel, old, new in (("library/release.json", "2.6.14", "2.6.15"),
                      ("library/pyproject.toml", "2.6.14", "2.6.15")):
    p = Path(rel); s = p.read_text(encoding="utf-8")
    if new in s and old not in s:
        continue
    assert old in s, rel
    p.write_text(s.replace(old, new, 1), encoding="utf-8", newline="\n")
print("bumped library metadata")
PYY
mkdir -p "$OUT"
PYTHONPATH="$REPO" "$PY" -m operonsi_library_builder build --source "$REPO/library/seed" \
    --output "$OUT" --name main --version 2.6.15 --minimum-application 5.11.4 2>&1 | tail -5
PYTHONPATH="$REPO" "$PY" -m operonsi_library_builder verify "$OUT/operonsi-library-main-v2.6.15.operon-library.zip" 2>&1 | tail -3
ls -la "$OUT"
echo LIB-DONE-2615
