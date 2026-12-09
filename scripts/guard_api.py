#!/usr/bin/env python3
"""API surface guard: assert the routes the 6.0.0 acceptance requires exist.

This is intentionally a source-level check: the release gate runs it before the
desktop/remote E2E phases, where the real HTTP calls are the evidence.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "operon" / "control_api.py"


def main() -> int:
    source = CONTROL.read_text(encoding="utf-8")
    required = {
        "libraries/restore": "restore",
        "updates/check": "updates",
        "settings/network": "settings",
        "capabilities": "capabilities",
    }
    problems = []
    for needle, label in required.items():
        if needle not in source:
            problems.append(f"{label} route missing ({needle})")
    if not (ROOT / "tests" / "test_libraries_restore.py").is_file():
        problems.append("restore acceptance test missing")
    if problems:
        print("FAIL guard_api")
        for problem in problems:
            print("-", problem)
        return 1
    print("PASS guard_api")
    return 0


if __name__ == "__main__":
    sys.exit(main())
