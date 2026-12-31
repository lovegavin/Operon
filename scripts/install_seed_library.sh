#!/usr/bin/env bash
# Install the shipped operator-library wheel into a cleanly installed root.
# Usage: install_seed_library.sh <root> <wheel>   (prints JSON summary)
set -euo pipefail
ROOT="$1"; WHEEL="$2"
"$ROOT/bin/operonsi" account bootstrap-token --token-file "$ROOT/data/root/bootstrap-token" >/dev/null 2>&1 || true
PW=$("$ROOT/bin/operonsi" account bootstrap --user admin --token-file "$ROOT/data/root/bootstrap-token" --json 2>&1 >/dev/null | sed -n "s/^one-time password for 'admin': //p")
if [ -z "${PW:-}" ]; then
  echo "seed-library: bootstrap did not yield an owner password (root already bootstrapped?)" >&2
  exit 1
fi
printf '%s' "$PW" | "$ROOT/bin/operonsi" login --user admin --password-stdin --json >/dev/null
TICKET=$(printf '%s' "$PW" | "$ROOT/bin/operonsi" elevated issue --purpose library-installer.install --password-stdin --json | sed -n 's/.*"token": "\([^"]*\)".*/\1/p')
"$ROOT/bin/operonsi" --ticket "$TICKET" --json library-installer install --file "$WHEEL" >/dev/null
python3 - "$ROOT" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
installed = []
for path in (root / "data" / "libraries").glob("*/[0-9]*"):
    if path.is_dir() and (path / "manifest.json").is_file():
        doc = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        installed.append({"library": path.parent.name, "version": doc.get("version"),
                          "digest": doc.get("digest"), "operators": len(doc.get("operators", []))})
print(json.dumps({"libraries": installed}))
PY
