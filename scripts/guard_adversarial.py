#!/usr/bin/env python3
"""Adversarial guard: assert the protocol-violation suite stays red/rejecting."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "tests" / "test_archive_extraction.py"
FIXTURES = ROOT / "tests" / "fixtures" / "protocols"


def main() -> int:
    problems = []
    source = ARCHIVE.read_text(encoding="utf-8")
    if "capsule_path_rejected" not in source:
        problems.append("archive tests do not assert the rejection contract")
    if "xfail" in source:
        problems.append("archive tests still mark expected failure")
    if not FIXTURES.is_dir():
        problems.append("protocol fixtures directory missing")
    else:
        CF_REQUIRED = [f"CF-{n}" for n in (2, 5, 8, 9, 10, 11, 18, 19, 21, 22)]
        missing = [name for name in CF_REQUIRED if not (FIXTURES / name).exists()]
        if missing:
            problems.append("missing fixtures: " + ", ".join(missing))
    if problems:
        print("FAIL guard_adversarial")
        for problem in problems:
            print("-", problem)
        return 1
    print("PASS guard_adversarial")
    return 0


if __name__ == "__main__":
    sys.exit(main())
