#!/usr/bin/env bash
# Build reproducible Operon 1.0.2 release artifacts (candidate or final).
#
# Usage (from the WSL checkout):
#   bash scripts/build_release.sh [legacy-build-number] <new-output-dir-inside-repo> [log-dir]
#
# The numeric stamp is derived from the product version by default.
#
# Requires the dev build dependencies on Linux and Windows Python with csc
# reachable through WSL interop. Stage the ZIP from build_operator_runtime.py
# in build/operator-assets or pass its path as OPERON_OPERATOR_RUNTIME.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
if [[ $# -ge 2 && $1 =~ ^[1-9][0-9]*$ ]]; then
  BUILD="$1"
  shift
else
  BUILD="$(python3 -c 'from operon.version import release_stamp; print(release_stamp())')"
fi
if [[ $# -lt 1 || $# -gt 2 ]] || (( BUILD <= 80 )); then
  echo "usage: $0 [legacy-build-number] <new-output-dir-inside-repo> [log-dir]" >&2
  exit 2
fi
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
# Check the inputs before producing any archives or checksum files.
missing=0
RUNTIME_FILE=cpython-3.12.16-linux-windows-x86_64.zip
OPERATOR_RUNTIME="${OPERON_OPERATOR_RUNTIME:-build/operator-assets/$RUNTIME_FILE}"
for required in build/python-runtime-linux/bin/python3 build/python-runtime/python.exe \
                "build/desktop/Operon Studio.exe" library/tables/pyproject.toml library/tables/setup.py \
                assets/tables/m49-regions.csv "$OPERATOR_RUNTIME"; do
  if [[ ! -f "$required" || ! -s "$required" ]]; then
    echo "error: missing or empty build input: $required" >&2
    missing=1
  fi
done
if [[ -f build/python-runtime-linux/bin/python3 && ! -x build/python-runtime-linux/bin/python3 ]]; then
  echo "error: build/python-runtime-linux/bin/python3 is not executable" >&2
  missing=1
fi
if ! command -v python.exe >/dev/null 2>&1; then
  echo "error: python.exe not reachable through WSL interop" >&2
  missing=1
fi
if (( missing )); then exit 1; fi

LOG_DIR="${2:-$OUT-logs}"
mkdir -p "$LOG_DIR"
LOG_DIR="$(cd "$LOG_DIR" && pwd -P)"

# Record the live working-tree state. The release is only final after the lead
# freezes this tree and the artifacts are rebuilt from that frozen snapshot.
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-0}"
export PYTHONDONTWRITEBYTECODE=1
exec > >(tee "$LOG_DIR/build.log") 2>&1
echo "operon-release build=$BUILD root=$ROOT out=$OUT"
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
  sha256sum -- "$OPERATOR_RUNTIME"
  for d in build/python-runtime build/python-runtime-linux build/desktop; do
    if [ -d "$d" ]; then
      find "$d" -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum --
    fi
  done
}
echo "=== source snapshot (before build) ==="
echo "snapshot_before_at=$(date -Is)"
write_snapshot > "$SNAP.before"

echo "=== separate operator runtime asset ==="
python3 - "$OPERATOR_RUNTIME" "$OUT" <<'PYTHON'
from pathlib import Path
import sys
from scripts.build_operator_runtime import publish

print(publish(Path(sys.argv[1]), Path(sys.argv[2])))
PYTHON

echo "=== separate table library wheel ==="
python3 - "$OUT" <<'PYTHON'
from pathlib import Path
import sys
from scripts.build_windows_setup import build_table_wheel, check_runtime_tree

check_runtime_tree(Path("build/python-runtime-linux"))
check_runtime_tree(Path("build/python-runtime"))
print("wheel:", build_table_wheel(Path(sys.argv[1])))
PYTHON

echo "=== package_release (root zip) ==="
python3 scripts/package_release.py --build "$BUILD" --output-dir "$OUT"
python3 scripts/package_release.py --check "$OUT/operon-1.0.2-$BUILD.zip"

echo "=== package_studio (Studio zip + studio-$BUILD.json) ==="
python3 scripts/package_studio.py --build "$BUILD" --output-dir "$OUT"

echo "=== build_platform_packages (Linux tar + Windows payload zip) ==="
python3 scripts/build_platform_packages.py --build "$BUILD" --release-dir "$OUT" \
  --linux-runtime build/python-runtime-linux --docs "" \
  --studio "$OUT/studio-1.0.2-$BUILD.zip"

echo "=== build_windows_setup (Windows Python via WSL interop) ==="
# Pass paths relative to the UNC working directory for Windows Python.
python.exe scripts/build_windows_setup.py \
  --release "$REL_OUT/operon-1.0.2-$BUILD.zip" --build "$BUILD" --out "$REL_OUT"

echo "=== checked independent table downloads ==="
python3 - "$OUT" <<'PYTHON'
from pathlib import Path
import sys
from scripts.build_portable import publish_table_files
from scripts.build_windows_setup import TABLE_WHEEL

out = Path(sys.argv[1])
print(publish_table_files(out, out / "packages" / TABLE_WHEEL))
PYTHON

echo "=== SHA256SUMS ==="
(
  cd "$OUT"
  sha256sum \
    "operon-1.0.2-$BUILD-linux-x86_64.tar.gz" \
    "operon-1.0.2-$BUILD-windows-x64-setup.exe" \
    "operon-1.0.2-$BUILD-windows-x86_64.zip" \
    "operon-1.0.2-$BUILD.zip" \
    packages/operon_table_library-1.4.1-py3-none-any.whl \
    operon_table_library-1.4.1-py3-none-any.whl \
    m49-regions.csv \
    "$RUNTIME_FILE" \
    "studio-1.0.2-$BUILD.zip" > SHA256SUMS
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
