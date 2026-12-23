#!/usr/bin/env python3
"""Check the file set in docs/protocol/README.md and the public product identity."""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from operon import version

PROTOCOL_DIR = ROOT / "docs/protocol"
PROTOCOL_FILES = {
    "operator.md", "operator-library.md", "graph.md", "capsule.md",
    "asset-library.md", "asset-plan.md", "capsule-run.md",
}


def check() -> list[str]:
    """Report missing, unreadable or unexpected files and product identity fields."""
    problems = []
    expected = PROTOCOL_FILES | {"README.md"}
    try:
        entries = {path.name: path for path in PROTOCOL_DIR.iterdir()}
    except OSError:
        return ["cannot read docs/protocol"]

    for name in sorted(expected - entries.keys()):
        problems.append(f"missing protocol file: {name}")
    for name in sorted(entries.keys() - expected):
        problems.append(f"unexpected protocol file: {name}")
    for name in sorted(expected & entries.keys()):
        path = entries[name]
        try:
            content = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        except (OSError, UnicodeError):
            problems.append(f"cannot read protocol file as UTF-8: {name}")
            continue
        if not content.strip():
            problems.append(f"empty or invalid protocol file: {name}")
        elif name == "README.md":
            links = re.findall(r"^-\s+\[[^\]]+\]\(([^)]+)\)", content, re.MULTILINE)
            if sorted(links) != sorted(PROTOCOL_FILES):
                problems.append("README.md must link each protocol file exactly once")

    identity = version.identity()
    if not isinstance(identity, dict) or set(identity) != {"product", "version", "build", "data_schema"}:
        problems.append("unexpected product identity fields")
    return problems


def main() -> int:
    problems = check()
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(f"PASS: {len(PROTOCOL_FILES)} fixed protocols readable, product identity checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
