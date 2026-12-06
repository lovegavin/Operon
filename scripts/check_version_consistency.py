"""Guards the single version source declared in pyproject.toml.

The build pipeline still writes the JavaScript package version, because the
frontend build reads it directly.  This check keeps both declarations honest
without changing that build path.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_VERSION = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)


def read_pyproject_version(root: Path) -> str:
    match = _VERSION.search((root / "pyproject.toml").read_text(encoding="utf-8"))
    if not match:
        raise SystemExit("pyproject.toml does not declare a version")
    return match.group(1)


def read_package_version(root: Path) -> str:
    return json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    root = Path(args.root)
    declared = read_pyproject_version(root)
    packaged = read_package_version(root)
    if declared != packaged:
        print(f"version mismatch: pyproject.toml={declared} frontend/package.json={packaged}")
        return 1
    print(f"version consistent: {declared}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
