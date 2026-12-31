#!/usr/bin/env bash
# Build reproducible OperonSI 0.0.0 build-80 release artifacts (candidate or final).
#
# Usage (from the WSL checkout):
#   bash scripts/build80_release.sh <new-output-dir-inside-repo> [log-dir]
#
# Requires Linux/WSL python3 plus Windows Python reachable as `python.exe`
# through WSL interop (the Windows setup builder needs Windows pywin32 and csc).
# The output directory must be new/empty; this script never touches build 79.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "usage: $0 <new-output-dir-inside-repo> [log-dir]" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
ARG_OUT="${1%/}"
mkdir -p "$ARG_OUT"
OUT="$(cd "$ARG_OUT" && pwd -P)"
case "$OUT" in
  "$ROOT"/*) REL_OUT="${OUT#"$ROOT"/}" ;;
  *) echo "error: output directory must be inside the checkout: $ROOT" >&2; exit 2 ;;
esac
if [[ -n "$(find "$OUT" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "error: output directory is not empty: $OUT (use a new output directory)" >&2
  exit 2
fi
LOG_DIR="${2:-$OUT-logs}"
mkdir -p "$LOG_DIR"
LOG_DIR="$(cd "$LOG_DIR" && pwd -P)"

# Record the live working-tree state. The release is only final after the lead
# freezes this tree and the artifacts are rebuilt from that frozen snapshot.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-0}"
export PYTHONDONTWRITEBYTECODE=1
exec > >(tee "$LOG_DIR/build.log") 2>&1
echo "build80-release root=$ROOT out=$OUT"
echo "started=$(date -Is) SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH"
echo "source HEAD=$(git rev-parse HEAD 2>/dev/null || echo unknown) dirty_entries=$(git status --porcelain | wc -l)"

SNAP="$LOG_DIR/source-snapshot.txt"
write_snapshot() {
  # Do not embed the wall-clock time: it caused a false "source changed" result.
  echo "HEAD=$(git rev-parse HEAD 2>/dev/null || echo unknown)"
  echo "--- git status --porcelain=v1 -uall ---"
  git status --porcelain=v1 -uall
  echo "--- git diff --binary sha256 ---"
  git diff --binary | sha256sum
  echo "--- git diff --cached --binary sha256 ---"
  git diff --cached --binary | sha256sum
  echo "--- tracked + untracked nonignored files: sha256 path ---"
  git ls-files -z -co --exclude-standard | LC_ALL=C sort -z | while IFS= read -r -d "" f; do
    if [ -f "$f" ]; then sha256sum -- "$f"; fi
  done
  echo "--- ignored build inputs: sha256 path ---"
  for d in build/python-runtime build/python-runtime-linux build/desktop; do
    if [ -d "$d" ]; then
      find "$d" -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum --
    fi
  done
}
echo "=== source snapshot (before build) ==="
echo "snapshot_before_at=$(date -Is)"
write_snapshot > "$SNAP.before"

echo "=== package_release (root zip) ==="
python3 scripts/package_release.py --build 80 --output-dir "$OUT"
python3 scripts/package_release.py --check "$OUT/operonsi-0.0.0-80.zip"

echo "=== package_studio (Studio zip + studio-80.json) ==="
python3 scripts/package_studio.py --build 80 --output-dir "$OUT"

echo "=== build_platform_packages (Linux tar + Windows payload zip) ==="
python3 scripts/build_platform_packages.py --build 80 --release-dir "$OUT" \
  --linux-runtime build/python-runtime-linux --docs docs/user \
  --studio "$OUT/studio-0.0.0-80.zip"

echo "=== seed library wheel ==="
python3 - "$OUT" <<'PY'
import sys
from operonsi.libraries.package import build_library_wheel

print("wheel:", build_library_wheel("library/seed", out=sys.argv[1]))
PY

echo "=== python reference slot ==="
python3 - "$OUT" <<'PY'
import sys
from pathlib import Path
from operonsi.slots.package import build_slot_package

out = Path(sys.argv[1])
print("slot:", build_slot_package("slots/python", out=out, force=True))
PY

echo "=== build_windows_setup (Windows Python 3.12 via WSL interop) ==="
if ! command -v python.exe >/dev/null 2>&1; then
  echo "error: python.exe not reachable through WSL interop; cannot build the setup exe" >&2
  exit 1
fi
# Pass paths relative to the UNC working directory: absolute \\wsl.localhost
# arguments are mangled by Windows Python's WSL argv handling. build_windows_setup
# reads the two sibling packages from the release directory and copies them here.
python.exe scripts/build_windows_setup.py \
  --release "$REL_OUT/operonsi-0.0.0-80.zip" --build 80 --out "$REL_OUT"

# The setup builder copies the two external packages into packages/ from the
# release directory.  Keep the canonical build-79-style layout: the packages
# live only under packages/, not as duplicate top-level files.
echo "=== canonical package layout ==="
rm -f -- "$OUT/operonsi_library-operonsi-seed-0.0.0-py3-none-any.whl" \
  "$OUT/python-1.0.0.opslot"

echo "=== SHA256SUMS ==="
(
  cd "$OUT"
  sha256sum \
    operonsi-0.0.0-80-linux-x86_64.tar.gz \
    operonsi-0.0.0-80-windows-x64-setup.exe \
    operonsi-0.0.0-80-windows-x86_64.zip \
    operonsi-0.0.0-80.zip \
    packages/operonsi_library-operonsi-seed-0.0.0-py3-none-any.whl \
    packages/python-1.0.0.opslot \
    studio-0.0.0-80.zip > SHA256SUMS
  sha256sum -c SHA256SUMS
) | tee "$LOG_DIR/sha256sum-check.log"

echo "=== source snapshot (after build) ==="
echo "snapshot_after_at=$(date -Is)"
write_snapshot > "$SNAP.after"
if cmp -s "$SNAP.before" "$SNAP.after"; then
  cp "$SNAP.after" "$SNAP"
  echo "SOURCE_SNAPSHOT_STABLE sha256=$(sha256sum "$SNAP" | cut -d' ' -f1)"
else
  echo "SOURCE_SNAPSHOT_CHANGED during build: not a frozen snapshot" >&2
  echo "finished=$(date -Is)"
  ls -l "$OUT" "$OUT/packages"
  exit 3
fi

echo "finished=$(date -Is)"
ls -l "$OUT" "$OUT/packages"
